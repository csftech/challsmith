import dataclasses
import io
import os
import re
import subprocess
import sys

import pytest

from app.cli import release as cli
from app.clients import ctfd_client
from app.clients.git_client import GitRepo
from app.repositories import challenge_repository, publish_batch_repository, publish_run_repository, setting_repository
from app.schemas import challenge_schema
from app.services import (challenge_service, cleanup_service, image_cleanup_service, network_service,
                          publish_batch_service, release_service)
from app.utils import archive_util, hash_util
from test_publish import FakeCtfd, FakeDocker, factory
from test_publish_batches import FailFor


def folders(db, *slugs):
    """The folders of new challenges, as a backup or a repository holds them; the database keeps none of them."""
    for slug in slugs:
        challenge_service.create_challenge(db, slug, "php", slug.upper())
    out = {}
    for ch in challenge_repository.list_all(db):
        _, meta, files = challenge_service.load_challenge(db, ch.slug)
        out[ch.slug] = challenge_schema.to_folder(meta, files)
        challenge_repository.delete_challenge(db, ch)
    db.commit()
    return out


def in_the_database(db, slug, ctfd_id):
    """A challenge of the database that is on CTFd as ctfd_id."""
    challenge_service.create_challenge(db, slug, "php", slug.upper())
    challenge_repository.update_by_slug(db, slug, {"ctfd_id": ctfd_id})
    db.commit()


def slugs_in_the_database(db):
    return sorted(ch.slug for ch in challenge_repository.list_all(db))


@pytest.fixture
def ctfd(monkeypatch):
    """The fake CTFd the CLI gets; deleted lists the CTFd ids of the challenges deleted on it."""
    fake = FakeCtfd()
    monkeypatch.setattr(cli.ctfd_client, "CtfdClient", lambda *args: fake)
    return fake


@pytest.fixture
def cleanups(monkeypatch, tmp_path, ctfd):
    """What the CLI runs with: the fake CTFd, run_cleanup replaced by a list of its calls, and the network folder in
    tmp_path, without host-ip until a test writes one."""
    calls = []

    def run_cleanup(db, cm, ctfd, docker, registry, log):
        calls.append(log)
        return {"instances": 0}

    monkeypatch.setattr(cleanup_service, "run_cleanup", run_cleanup)
    network = dataclasses.replace(network_service.get_settings(), network_dir=str(tmp_path))
    monkeypatch.setattr(network_service, "get_settings", lambda: network)
    return calls


def release(monkeypatch, argv, stdin=b"", docker=None):
    """Runs the CLI with stdin and a fake Docker, FakeDocker unless one is given."""
    monkeypatch.setattr(cli.docker_client, "DockerOps", lambda: docker or FakeDocker())
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin)))
    return cli.main(argv)


def test_archive_release_publishes_every_challenge_and_cleans_up(db, cleanups, monkeypatch, capsys, tmp_path):
    (tmp_path / "host-ip").write_text("192.168.56.10\n")
    data = archive_util.make_tar_gz(folders(db, "a", "b"))
    assert release(monkeypatch, ["--archive", "-"], data) == 0
    assert len(cleanups) == 1
    items = publish_batch_service.latest(db)["items"]
    assert [(i["slug"], i["status"]) for i in items] == [("a", "succeeded"), ("b", "succeeded")]
    assert capsys.readouterr().out == (
        "Publishing every challenge, one build after another: this can take a while.\n"
        "\n"
        "Summary\n"
        "  source     backup archive\n"
        "  imported   2 challenges\n"
        "  removed    0 challenges\n"
        "  published  2 of 2\n"
        "  cleanup    done\n"
        "  CTFd       http://192.168.56.10:8000\n"
        "  result     OK\n"
    )


def test_invalid_challenge_stops_before_anything_is_applied(db, cleanups, ctfd, monkeypatch, capsys):
    source = folders(db, "a")
    source["b"] = source["a"]  # its challenge.yml names the slug a
    in_the_database(db, "z", 7)  # not in the source, and kept all the same
    assert release(monkeypatch, ["--archive", "-"], archive_util.make_tar_gz(source)) == 1
    assert slugs_in_the_database(db) == ["z"]
    assert ctfd.deleted == []
    assert publish_batch_repository.latest(db) is None
    assert cleanups == []
    assert capsys.readouterr().out == (
        "\n"
        "Invalid challenges, so nothing was imported:\n"
        "  b: folder name 'b' does not match the slug 'a' in challenge.yml\n"
        "Summary\n"
        "  source     backup archive\n"
        "  imported   nothing (invalid challenges above)\n"
        "  removed    nothing\n"
        "  published  skipped\n"
        "  cleanup    skipped\n"
        "  CTFd       http://<VM-IP>:8000\n"
        "  result     FAILED\n"
    )


def test_failed_publish_skips_the_cleanup(db, cleanups, monkeypatch, capsys):
    data = archive_util.make_tar_gz(folders(db, "a", "b"))
    assert release(monkeypatch, ["--archive", "-"], data, FailFor("b")) == 1
    assert cleanups == []
    # the image tag ends with a hash of the challenge's files
    out = re.sub(r"(?<=/b-app:)[0-9a-f]{12}\b", "<hash>", capsys.readouterr().out)
    assert out == (
        "Publishing every challenge, one build after another: this can take a while.\n"
        "\n"
        "The end of the publish log of b:\n"
        "    building localhost:5000/challsmith/b-app:<hash>\n"
        "    step 1/1\n"
        "    FAILED: boom\n"
        "\n"
        "Challenges that were not published:\n"
        "  b: boom\n"
        "Summary\n"
        "  source     backup archive\n"
        "  imported   2 challenges\n"
        "  removed    0 challenges\n"
        "  published  1 of 2\n"
        "  cleanup    skipped\n"
        "  CTFd       http://<VM-IP>:8000\n"
        "  result     FAILED\n"
    )


def test_a_failed_publish_shows_the_last_20_lines_of_its_log(db, cleanups, monkeypatch, capsys):
    data = archive_util.make_tar_gz(folders(db, "a", "b"))
    docker = FailFor("b")
    docker.leak = [f"output {n}" for n in range(30)]  # what every build prints, b's and a's
    assert release(monkeypatch, ["--archive", "-"], data, docker) == 1
    out = capsys.readouterr().out
    log = [line for line in out.splitlines() if line.startswith("    ")]
    assert log == [f"    output {n}" for n in range(12, 30)] + ["    step 1/1", "    FAILED: boom"]
    assert "publish log of b" in out and "publish log of a" not in out


def test_git_release_does_not_store_the_token(db, cleanups, monkeypatch, capsys, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    seed = {"remote_url": str(remote), "branch": "main", "dir": "challenges", "author_name": "a", "author_email": "a@a"}
    assert GitRepo(tmp_path / "seed", seed, {}).commit_and_push(folders(db, "a", "b"), "seed", push=True)["pushed"]
    logins = []

    class Recording(GitRepo):
        def __init__(self, workdir, settings, proxy_env):
            logins.append((settings["username"], settings["token"]))
            super().__init__(workdir, settings, proxy_env)

    monkeypatch.setattr(release_service.git_client, "GitRepo", Recording)
    monkeypatch.setenv("CHALLSMITH_GIT_USER", "trainer")
    monkeypatch.setenv("CHALLSMITH_GIT_TOKEN", "fake-token-5f2a")
    assert release(monkeypatch, ["--git", remote.as_uri()]) == 0
    assert logins == [("trainer", "fake-token-5f2a")]
    # gone from the environment that the commands of the release, docker's among them, inherit
    assert "CHALLSMITH_GIT_USER" not in os.environ and "CHALLSMITH_GIT_TOKEN" not in os.environ
    out, err = capsys.readouterr()
    assert "fake-token-5f2a" not in out + err
    assert f"  source     git {remote.as_uri()} (main, challenges)\n  imported   2 challenges\n" in out
    assert len(cleanups) == 1
    assert setting_repository.get(db, "git") is None


class InterruptedBuild(FakeDocker):
    """Ctrl-C during a build."""

    def build(self, context_dir, tag, log, secrets=None, proxy_env=None):
        raise KeyboardInterrupt


def test_interrupted_publish_leaves_no_running_batch(db, monkeypatch):
    for slug in ("a", "b"):
        challenge_service.create_challenge(db, slug, "php", slug.upper())
    with pytest.raises(KeyboardInterrupt):
        release_service.publish_all(factory, InterruptedBuild(), FakeCtfd())
    assert not publish_batch_repository.any_running(db)
    # a publish left running would hold the next release up at its challenge, and refuse the cleanup
    assert not publish_run_repository.any_running(db)
    monkeypatch.setattr(publish_batch_service, "_wait", lambda: pytest.fail("waited for a publish left running"))
    items = release_service.publish_all(factory, FakeDocker(), FakeCtfd())
    assert [(i["slug"], i["status"]) for i in items] == [("a", "succeeded"), ("b", "succeeded")]


@pytest.mark.parametrize("argv", [
    [],
    ["--git", "https://git.example/challenges.git", "--archive", "-"],
    ["--archive", "-", "--branch", "dev"],
])
def test_usage_errors_exit_2(argv):
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert e.value.code == 2


def test_a_source_without_challenges_fails(db, cleanups, ctfd, monkeypatch, capsys):
    in_the_database(db, "z", 7)  # an empty source never empties the database
    assert release(monkeypatch, ["--archive", "-"], archive_util.make_tar_gz({})) == 1
    assert "no challenges found in backup archive" in capsys.readouterr().err
    assert slugs_in_the_database(db) == ["z"]
    assert ctfd.deleted == []
    assert cleanups == []


def test_a_conflict_takes_the_source(db):
    source = folders(db, "a")
    challenge_service.create_challenge(db, "a", "php", "Edited here")
    # a base that is neither side: both changed since the last import, which the preview calls a conflict
    challenge_repository.update_by_slug(db, "a", {"sync_hash": "older"})
    db.commit()
    imported = release_service.import_archive(db, archive_util.make_tar_gz(source))
    assert imported == {"source": "backup archive", "imported": ["a"], "invalid": {}}
    db.expire_all()
    assert challenge_service.meta_of(challenge_repository.get_by_slug(db, "a")).name == "A"


def test_a_challenge_changed_only_here_takes_the_source(db):
    source = folders(db, "a")
    challenge_service.create_challenge(db, "a", "php", "Edited here")
    meta, files = challenge_schema.from_folder(source["a"])
    # the source is what the last import brought, and only the database changed since: the preview's db_changed
    challenge_repository.update_by_slug(db, "a", {"sync_hash": hash_util.content_hash(meta, files)})
    db.commit()
    assert release_service.import_archive(db, archive_util.make_tar_gz(source))["imported"] == ["a"]
    db.expire_all()
    assert challenge_service.meta_of(challenge_repository.get_by_slug(db, "a")).name == "A"


def test_a_challenge_the_source_does_not_have_is_removed(db, cleanups, ctfd, monkeypatch, capsys):
    data = archive_util.make_tar_gz(folders(db, "a", "b"))
    in_the_database(db, "c", 7)
    assert release(monkeypatch, ["--archive", "-"], data) == 0
    assert ctfd.deleted == [7]
    assert slugs_in_the_database(db) == ["a", "b"]
    out = capsys.readouterr().out
    assert out.startswith("Removing c: not in the source.\n")
    assert "  imported   2 challenges\n  removed    1 challenge\n  published  2 of 2\n" in out


class CtfdDown(FakeCtfd):
    def delete_challenge(self, cid):
        raise ctfd_client.CtfdError("connection refused")


def test_a_failed_removal_stops_the_release(db, cleanups, monkeypatch, capsys):
    data = archive_util.make_tar_gz(folders(db, "a"))
    in_the_database(db, "c", 7)
    monkeypatch.setattr(cli.ctfd_client, "CtfdClient", lambda *args: CtfdDown())
    assert release(monkeypatch, ["--archive", "-"], data) == 1
    assert slugs_in_the_database(db) == ["a", "c"]
    assert publish_batch_repository.latest(db) is None
    assert cleanups == []
    assert capsys.readouterr().out == (
        "Removing c: not in the source.\n"
        "\n"
        "could not delete the CTFd challenge: connection refused\n"
        "Summary\n"
        "  source     backup archive\n"
        "  imported   1 challenge\n"
        "  removed    failed\n"
        "  published  skipped\n"
        "  cleanup    skipped\n"
        "  CTFd       http://<VM-IP>:8000\n"
        "  result     FAILED\n"
    )


def ctrl_c(*args):
    raise KeyboardInterrupt


def test_a_challenge_removed_by_a_release_comes_back_with_the_source(db, cleanups, monkeypatch, tmp_path):
    source = folders(db, "a", "b")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    seed = GitRepo(tmp_path / "seed", {"remote_url": str(remote), "branch": "main", "dir": "challenges",
                                       "author_name": "a", "author_email": "a@a"}, {})
    assert seed.commit_and_push(source, "a and b", push=True)["pushed"]
    assert release(monkeypatch, ["--git", remote.as_uri()]) == 0
    assert seed.commit_and_push({"a": source["a"]}, "without b", push=True, remove=["b"])["pushed"]
    # Ctrl-C once b has left the database, while its images are removed
    with monkeypatch.context() as interrupted:
        interrupted.setattr(image_cleanup_service, "ctfd_repos", ctrl_c)
        assert release(monkeypatch, ["--git", remote.as_uri()]) == 1
    assert slugs_in_the_database(db) == ["a"]
    assert seed.commit_and_push(source, "b again", push=True)["pushed"]
    assert release(monkeypatch, ["--git", remote.as_uri()]) == 0
    assert slugs_in_the_database(db) == ["a", "b"]
