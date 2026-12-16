"""The release of python -m app.cli.release, which stands in for the web app on Alpine: CTFd and the database are made
to match a Git repository or a backup archive. Every challenge of the source is imported, its version winning wherever
the two differ, and the challenges it does not have are deleted; then every challenge is published in one bulk publish
that this process runs, and once all of them are published the pre-release cleanup runs."""
import tempfile
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session

from app.clients import ctfd_client, docker_client, git_client
from app.core.config import get_settings
from app.models import PublishBatchItem
from app.repositories import challenge_repository, publish_batch_repository, publish_run_repository
from app.services import challenge_service, cleanup_service, publish_batch_service, sync_service
from app.services.errors import BadRequest, DomainError

# a skipped challenge is on CTFd already and unchanged since its last publish, or was deleted during the release
PUBLISHED = ("succeeded", "skipped")
LOG_LINES = 20  # of a failed publish's log, which Alpine has no web app to show in full


def import_git(db: Session, url: str, branch: str, directory: str, username: str, token: str | None) -> dict:
    """Imports the challenges of a branch. The settings, the login among them, exist only in this call: none is stored."""
    settings = {**sync_service.DEFAULT_GIT, "remote_url": url, "branch": branch, "dir": directory,
                "username": username, "token": token}
    sync_service.check_git_settings(settings)
    # The web app's Git export queue, emptied: releases run on Alpine, where nothing exports to Git, and the preview
    # skips a challenge of the source whose slug is in the queue, as deleted here. A release's delete puts its slug
    # there, also when Ctrl-C cuts the delete short.
    challenge_service.clear_git_removals(db, challenge_service.pending_git_removals(db))
    db.commit()
    # a clone of its own, deleted at the end: the VM keeps no copy of the repository's history, and the web app's sync,
    # which runs in another process, keeps its own
    with tempfile.TemporaryDirectory() as temp:
        repo = git_client.GitRepo(Path(temp) / "repo", settings, get_settings().proxy_env)
        preview = sync_service.repo_preview(db, repo)
    return _import(db, f"git {url} ({branch}, {directory})", preview)


def import_archive(db: Session, data: bytes) -> dict:
    """Imports the challenges of a backup archive (GET /backup)."""
    return _import(db, "backup archive", sync_service.archive_preview(db, data))


def _import(db: Session, source: str, preview: dict) -> dict:
    """Applies a preview, writing the source's version of every challenge that differs from the database's. A preview
    with an invalid challenge writes nothing."""
    if not preview["items"]:
        raise BadRequest(f"no challenges found in {source}")
    invalid = {item["slug"]: item["error"] for item in preview["items"] if item["status"] == "invalid"}
    if invalid:
        return {"source": source, "imported": [], "invalid": invalid}
    # db_changed too: a challenge changed here since the last import also takes the source's version
    differ = ("conflict", "db_changed")
    decisions = {item["slug"]: "source" for item in preview["items"] if item["status"] in differ}
    applied = sync_service.apply(db, preview["preview_id"], decisions)["applied"]
    return {"source": source, "imported": applied, "invalid": {}}


def _remove_missing(
    db_factory: Callable[[], Session],
    imported: list[str],
    ctfd: ctfd_client.CtfdClient,
    docker: docker_client.DockerOps,
    registry,
    log: Callable[[str], None],
) -> list[str]:
    """Deletes from CTFd and the database each challenge that the source does not have, the way the web app deletes a
    challenge; returns their slugs."""
    removed = []
    with db_factory() as db:
        # the import applied every challenge of the source that the database holds, unchanged ones too
        missing = [ch.slug for ch in challenge_repository.list_all(db) if ch.slug not in imported]
        for slug in missing:
            log(f"Removing {slug}: not in the source.")
            # the row lock that start_run takes: no publish can start between the delete's checks and the delete
            ch, _, _ = challenge_service.load_challenge(db, slug, lock=True)
            challenge_service.delete_challenge(db, ch, ctfd, docker, registry)
            removed.append(slug)
    return removed


def publish_all(
    db_factory: Callable[[], Session],
    docker: docker_client.DockerOps,
    ctfd: ctfd_client.CtfdClient,
) -> list[dict]:
    """Publishes every challenge in one bulk publish; returns the slug, status, note and log of each. A failed publish
    has the last LOG_LINES lines of its log in log and the last one in note; the others have an empty log. Ctrl-C ends
    the batch as interrupted and fails the publish it was running."""
    with db_factory() as db:
        slugs = [ch.slug for ch in challenge_repository.list_all(db)]
        batch_id = publish_batch_service.create_batch(db, slugs)
    try:
        publish_batch_service.run_batch(db_factory, batch_id, docker, ctfd)
    except KeyboardInterrupt:
        # nothing else would end them: a running batch refuses the next release's, and a running publish holds that
        # one up at its challenge and refuses the cleanup
        with db_factory() as db:
            publish_batch_service.interrupt_running(db)
            publish_run_repository.fail_running(db, "publish interrupted\n")
            db.commit()
        raise
    with db_factory() as db:
        return [_outcome(db, item) for item in publish_batch_repository.items_of(db, batch_id)]


def _outcome(db: Session, item: PublishBatchItem) -> dict:
    note, log = item.note, []
    if item.status == "failed" and item.run_id is not None:
        log = publish_run_repository.get(db, item.run_id).log.splitlines()[-LOG_LINES:]
        # the error ends the log; for a build, that last line names the step that failed
        if note is None and log:
            note = log[-1].removeprefix("FAILED: ")
    return {"slug": item.slug, "status": item.status, "note": note, "log": log}


def release(
    db_factory: Callable[[], Session],
    imported: dict,
    docker: docker_client.DockerOps,
    ctfd: ctfd_client.CtfdClient,
    cm,
    registry,
    log: Callable[[str], None],
) -> dict:
    """The rest of a release once the import has run: the challenges that the source does not have are deleted, every
    challenge is published, and once all of them are, the pre-release cleanup runs. An import with invalid challenges
    goes no further. Returns the import's result with removed (the slugs deleted), published (the items of publish_all)
    and cleanup (the result of run_cleanup) added, each None until its step has finished, and error, the reason a step
    stopped as a whole."""
    out = {**imported, "removed": None, "published": None, "cleanup": None, "error": None}
    if imported["invalid"]:
        return out
    try:
        out["removed"] = _remove_missing(db_factory, imported["imported"], ctfd, docker, registry, log)
        log("Publishing every challenge, one build after another: this can take a while.")
        out["published"] = publish_all(db_factory, docker, ctfd)
        if all(item["status"] in PUBLISHED for item in out["published"]):
            with db_factory() as db:
                out["cleanup"] = cleanup_service.run_cleanup(db, cm, ctfd, docker, registry, log)
    except DomainError as e:
        out["error"] = e.detail
    return out
