import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.clients import git_client
from app.clients.git_client import GitError
from app.core.config import get_settings
from app.utils import archive_util, hash_util
from app.schemas import challenge_schema
from app.repositories import challenge_repository, setting_repository
from app.services import challenge_service
from app.services.errors import BadGateway, BadRequest, Conflict, NotFound, TooLarge

PREVIEW_TTL = 30 * 60
MAX_PREVIEWS = 4
MAX_UPLOAD = 100 * 1024 * 1024
DEFAULT_GIT = {"remote_url": "", "username": "", "token": None, "branch": "main", "dir": "challenges",
               "author_name": "challsmith", "author_email": "challsmith@localhost"}
_URL_PREFIXES = ("https://", "http://", "file://", "/")

# preview_id -> {"expires", "items"}; in-process (single uvicorn worker), lost on restart
_previews: dict[str, dict] = {}
_previews_lock = threading.Lock()


def git_root() -> Path:
    return Path(get_settings().data_dir) / "git"


def classify(base: str | None, db: str | None, src: str) -> str:
    if db is None:
        return "new"
    if db == src:
        return "unchanged"
    if db == base:
        return "source_changed"
    if src == base:
        return "db_changed"
    return "conflict"


# ---- git settings ----

def _git_settings(db: Session) -> dict:
    return {**DEFAULT_GIT, **(setting_repository.get(db, "git") or {})}


def get_git_settings(db: Session) -> dict:
    s = _git_settings(db)
    token = s.pop("token")
    return {**s, "token_set": bool(token)}


def check_git_settings(values: dict) -> None:
    """The checks of the remote, the branch and the folder; a release from Git makes them on settings it never stores."""
    if not values["remote_url"].startswith(_URL_PREFIXES):
        raise BadRequest("remote_url must start with https://, http:// or file:// (or be an absolute path)", code="invalid_remote_url")
    for key, ok in (("branch", git_client.valid_ref), ("dir", git_client.valid_dir)):
        if not ok(values[key]):
            raise BadRequest(f"invalid {key}", code="invalid_field")
    if "@" in urlsplit(values["remote_url"]).netloc:
        raise BadRequest("remote_url must not contain credentials; use the username and token fields", code="remote_credentials")


def put_git_settings(db: Session, values: dict) -> dict:
    check_git_settings(values)
    old = _git_settings(db)
    if values.get("token") is None:
        values["token"] = old["token"]
    setting_repository.put(db, "git", values)
    db.commit()
    return get_git_settings(db)


def _repo(db: Session) -> git_client.GitRepo:
    s = _git_settings(db)
    if not s["remote_url"]:
        raise BadRequest("the git remote is not configured", code="remote_not_configured")
    try:
        return git_client.GitRepo(git_root(), s, get_settings().proxy_env)
    except GitError as e:
        raise BadRequest(str(e), code="sync_failed")


# ---- export ----

def _folders(db: Session) -> dict[str, dict[str, bytes]]:
    out = {}
    for ch in challenge_repository.list_all(db):
        _, meta, files = challenge_service.load_challenge(db, ch.slug)
        out[ch.slug] = challenge_schema.to_folder(meta, files)
    return out


def _hash_of_folder(folder: dict[str, bytes]) -> str:
    # the folder is our own export of stored data, which may predate the flag_prefix rule
    meta, files = challenge_schema.from_folder(folder, limits=False, stored=True)
    return hash_util.content_hash(meta, files)


def git_export(db: Session, push: bool) -> dict:
    repo = _repo(db)
    removals = challenge_service.pending_git_removals(db)  # before the snapshot: a rename landing in between stays queued
    folders = _folders(db)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    result = repo.commit_and_push(folders, f"challsmith export {now}", push, remove=removals)
    # a failed or skipped push leaves origin without these versions: moving the base would let the old copy win later
    if result["error"] is None and (result["pushed"] or result["commit"] is None):
        skipped = set(result["skipped"])
        for slug, folder in folders.items():
            # the base is what git holds: with files skipped, a git import sees db_changed (or conflict), never
            # source_changed, so they go only if the git version is picked in a conflict
            exported = {p: b for p, b in folder.items() if f"{slug}/{p}" not in skipped}
            challenge_repository.update_by_slug(db, slug, {"sync_hash": _hash_of_folder(exported)})
        challenge_service.clear_git_removals(db, removals)  # only what was exported; a rename made meanwhile stays queued
        db.commit()
    return result


def backup(db: Session) -> tuple[str, bytes]:
    """The archive only; sync_hash stays, since the file may never be imported anywhere."""
    name = f"challsmith-backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.tar.gz"
    return name, archive_util.make_tar_gz(_folders(db))


# ---- preview / apply ----

def _prune() -> None:  # caller holds _previews_lock
    now = time.monotonic()
    for k in [k for k, v in _previews.items() if v["expires"] <= now]:
        del _previews[k]


def preview(db: Session, source: dict[str, dict[str, bytes]], invalid: dict[str, str] | None = None,
            kind: str = "git") -> dict:
    items, stored = [], {}
    removed = set(challenge_service.pending_git_removals(db)) if kind == "git" else set()
    for slug, err in sorted((invalid or {}).items()):
        items.append({"slug": slug, "status": "invalid", "error": err})
        stored[slug] = {"status": "invalid"}
    for slug, folder in sorted(source.items()):
        if slug in removed and challenge_repository.get_by_slug(db, slug) is None:  # renamed or deleted here; the next export drops it
            items.append({"slug": slug, "status": "deleted_here"})
            stored[slug] = {"status": "deleted_here", "db_hash": None}
            continue
        try:
            meta, files = challenge_schema.from_folder(folder)
            if meta.slug != slug:
                raise ValueError(f"folder name {slug!r} does not match the slug {meta.slug!r} in challenge.yml")
            if slug in challenge_schema.RESERVED_SLUGS:
                raise ValueError(f"slug {slug!r} is reserved")
            src_hash = hash_util.content_hash(meta, files)
        except ValueError as e:
            items.append({"slug": slug, "status": "invalid", "error": str(e)})
            stored[slug] = {"status": "invalid"}
            continue
        ch = challenge_repository.get_by_slug(db, slug)
        db_hash = None if ch is None else challenge_service.current_hash(db, ch)
        status = classify(None if ch is None else ch.sync_hash, db_hash, src_hash)
        items.append({"slug": slug, "status": status})
        stored[slug] = {"status": status, "src_hash": src_hash, "db_hash": db_hash}
        # what apply can write; db_changed only when a release asks for the source's version
        if status in ("new", "source_changed", "conflict", "db_changed"):
            stored[slug].update(meta=meta, files=files)
    pid = secrets.token_urlsafe(24)
    with _previews_lock:
        _prune()
        while len(_previews) >= MAX_PREVIEWS:
            del _previews[next(iter(_previews))]  # oldest first
        _previews[pid] = {"expires": time.monotonic() + PREVIEW_TTL, "items": stored, "kind": kind}
    return {"preview_id": pid, "items": items}


def git_preview(db: Session) -> dict:
    return repo_preview(db, _repo(db))


def repo_preview(db: Session, repo: git_client.GitRepo) -> dict:
    """The preview of what the branch of repo holds; a release from Git gives a repo of settings never stored."""
    try:
        with git_client.GitRepo.lock:
            repo.fetch()
            source = repo.read_tree()
            invalid = dict(repo.invalid)
    except GitError as e:
        raise BadGateway(str(e), code="sync_failed")
    return preview(db, source, invalid)


def archive_preview(db: Session, data: bytes) -> dict:
    if len(data) > MAX_UPLOAD:
        raise TooLarge("archive too large", code="archive_too_large")
    try:
        files = archive_util.extract_tar_gz(data)
    except ValueError as e:
        raise BadRequest(str(e), code="invalid_archive")
    source: dict[str, dict[str, bytes]] = {}
    for path, content in files.items():
        parts = path.split("/", 2)
        if len(parts) != 3 or parts[0] != "challenges":
            raise BadRequest(f"unexpected path in archive: {path!r} (only challenges/<slug>/... is allowed)", code="unexpected_archive_path")
        source.setdefault(parts[1], {})[parts[2]] = content
    return preview(db, source, kind="archive")


def apply(db: Session, preview_id: str, decisions: dict[str, str]) -> dict:
    with _previews_lock:
        _prune()
        pv = _previews.get(preview_id)
    if pv is None:
        raise NotFound("preview not found or expired; run the preview again", code="preview_not_found")
    items = pv["items"]
    missing = sorted(s for s, it in items.items() if it["status"] == "conflict" and s not in decisions)
    if missing:
        raise BadRequest(f"a decision (source or db) is required for: {', '.join(missing)}", code="decision_required")
    for slug, it in items.items():
        if it["status"] == "invalid":
            continue
        ch = challenge_repository.get_by_slug_for_update(db, slug)
        now = None if ch is None else challenge_service.current_hash(db, ch)
        if now != it["db_hash"]:
            db.rollback()
            raise Conflict(f"{slug} changed since the preview; run the preview again", code="changed_since_preview")
    applied = []
    for slug, it in items.items():
        status = it["status"]
        if status == "conflict":
            status = "source_changed" if decisions[slug] == "source" else "keep_db"
        elif status == "db_changed" and decisions.get(slug) == "source":
            # the web app decides conflicts only; a release takes the source's version wherever the two differ
            status = "source_changed"
        if status in ("new", "source_changed"):
            meta = it["meta"].model_dump(mode="json")
            ch = challenge_repository.get_by_slug(db, slug)
            if ch is None:
                if slug in challenge_schema.RESERVED_SLUGS:
                    raise BadRequest(f"slug {slug!r} is reserved", code="slug_reserved")
                challenge_repository.add(db, slug, meta, it["files"])
            else:
                challenge_repository.replace(db, ch, meta, it["files"])
            db.flush()
        elif status not in ("unchanged", "keep_db"):
            continue  # db_changed or invalid: nothing to do
        if pv["kind"] == "git":  # sync_hash tracks git only; an archive may carry older content than the base
            challenge_repository.update_by_slug(db, slug, {"sync_hash": it["src_hash"]})
        applied.append(slug)
    db.commit()
    with _previews_lock:
        if _previews.pop(preview_id, None) is None:
            raise NotFound("preview not found or expired; run the preview again", code="preview_not_found")
    return {"applied": applied}
