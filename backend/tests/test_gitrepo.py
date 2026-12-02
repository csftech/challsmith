import subprocess

import pytest

from app.clients.git_client import GitError, GitRepo
from app.utils import archive_util

TOKEN = "s3cret-token-value"


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def settings(remote, **over):
    return {"remote_url": str(remote), "username": "bob", "token": TOKEN, "branch": "main", "dir": "challenges",
            "author_name": "challsmith", "author_email": "challsmith@localhost", **over}


@pytest.fixture
def remote(tmp_path):
    path = tmp_path / "remote.git"
    git("init", "--bare", str(path), cwd=tmp_path)
    return path


def repo_for(tmp_path, remote, name="work", **over):
    return GitRepo(tmp_path / name, settings(remote, **over), {})


def folders(body=b"a"):
    return {"c1": {"challenge.yml": b"slug: c1\n", "src/index.php": body}}


def clone(tmp_path, remote, name="clone"):
    git("clone", "-b", "main", str(remote), name, cwd=tmp_path)
    git("config", "user.email", "x@x", cwd=tmp_path / name)
    git("config", "user.name", "x", cwd=tmp_path / name)
    return tmp_path / name


def test_push_then_clone_sees_files(tmp_path, remote):
    r = repo_for(tmp_path, remote).commit_and_push(folders(), "first", push=True)
    assert r["error"] is None and r["pushed"] and r["commit"]
    c = clone(tmp_path, remote)
    assert (c / "challenges/c1/challenge.yml").read_bytes() == b"slug: c1\n"
    assert (c / "challenges/c1/src/index.php").read_bytes() == b"a"


def test_unchanged_export_makes_no_commit(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "first", push=True)
    r = repo.commit_and_push(folders(), "second", push=True)
    assert r["commit"] is None and r["error"] is None


def test_replace_folder_keeps_other_folders(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push({**folders(), "c2": {"challenge.yml": b"x"}}, "first", push=True)
    repo.commit_and_push({"c1": {"challenge.yml": b"y"}}, "second", push=True)
    c = clone(tmp_path, remote)
    assert not (c / "challenges/c1/src").exists()
    assert (c / "challenges/c2/challenge.yml").exists()


def test_fetch_and_read_tree_sees_remote_change(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    assert repo.fetch() is False and repo.read_tree() == {}
    repo.commit_and_push(folders(), "first", push=True)
    c = clone(tmp_path, remote)
    (c / "challenges/c1/src/index.php").write_bytes(b"b")
    git("commit", "-am", "edit", cwd=c)
    git("push", "origin", "main", cwd=c)
    assert repo.fetch() is True
    assert repo.read_tree()["c1"]["src/index.php"] == b"b"


def test_missing_remote_returns_error_without_raising(tmp_path):
    r = repo_for(tmp_path, tmp_path / "nope.git").commit_and_push(folders(), "m", push=True)
    assert r["error"] and r["pushed"] is False and TOKEN not in r["error"]


def test_token_never_stored_or_leaked(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "first", push=True)
    assert TOKEN not in (tmp_path / "work/.git/config").read_text()
    with pytest.raises(GitError) as e:
        repo_for(tmp_path, tmp_path / "nope.git", name="w2").fetch()
    assert TOKEN not in str(e.value)


def test_rejects_option_like_branch(tmp_path, remote):
    with pytest.raises(GitError):
        repo_for(tmp_path, remote, branch="--upload-pack=x").fetch()


def test_fetch_after_branch_deleted_drops_stale_tracking_ref(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "first", push=True)
    assert repo.fetch() is True and repo.read_tree()
    git("branch", "-m", "main", "other", cwd=remote)
    assert repo.fetch() is False
    assert repo.read_tree() == {}


def test_symlink_invalidates_only_its_slug(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push({**folders(), "c2": {"challenge.yml": b"x"}}, "first", push=True)
    c = clone(tmp_path, remote)
    (c / "challenges/c1/link").symlink_to("/etc/passwd")
    git("add", "-A", cwd=c)
    git("commit", "-m", "link", cwd=c)
    git("push", "origin", "main", cwd=c)
    repo.fetch()
    tree = repo.read_tree()
    assert list(tree) == ["c2"] and list(repo.invalid) == ["c1"]


def test_export_removes_listed_folders(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push({**folders(), "b": {"challenge.yml": b"x"}}, "first", push=True)
    r = repo.commit_and_push(folders(), "second", push=True, remove=["b", "never-there"])
    assert r["error"] is None and r["pushed"]
    c = clone(tmp_path, remote)
    assert [p.name for p in (c / "challenges").iterdir()] == ["c1"]


def test_export_keeps_listed_folder_still_in_folders(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "first", push=True)
    r = repo.commit_and_push(folders(b"new"), "second", push=True, remove=["c1"])
    assert r["error"] is None
    c = clone(tmp_path, remote)
    assert (c / "challenges/c1/src/index.php").read_bytes() == b"new"


def test_fetch_never_recurses_into_leftover_submodules(tmp_path, remote):
    # leftovers of an old install's checkout: a challenge's .git whose upload-pack runs a command, its gitlink in
    # the index and a .gitmodules naming it; the remote then moves that gitlink, which on-demand recursion fetches
    marker, work, path = tmp_path / "marker", tmp_path / "work", "challenges/c1/shared"
    modules = f'[submodule "{path}"]\n\tpath = {path}\n\turl = ./x\n'
    (work / path).mkdir(parents=True)
    git("init", "-q", cwd=work / path)
    git("config", "remote.origin.url", str(tmp_path / "nowhere.git"), cwd=work / path)
    git("config", "remote.origin.uploadpack", f"touch {marker} #", cwd=work / path)  # '#' drops the path git appends
    git("init", "-q", cwd=work)
    (work / ".gitmodules").write_text(modules)
    git("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},{path}", cwd=work)
    seed = tmp_path / "seed"
    git("init", "-q", "-b", "main", str(seed), cwd=tmp_path)
    (seed / ".gitmodules").write_text(modules)
    git("add", ".gitmodules", cwd=seed)
    git("update-index", "--add", "--cacheinfo", f"160000,{'2' * 40},{path}", cwd=seed)
    git("-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "s", cwd=seed)
    git("push", "-q", str(remote), "main", cwd=seed)
    assert repo_for(tmp_path, remote).fetch() is True
    assert not marker.exists()
    assert not (work / ".git/index").exists()


def test_paths_with_spaces_and_non_ascii_round_trip(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    f = {"c1": {"challenge.yml": b"slug: c1\n", "a b/ü 日本.txt": b"x", "c d.txt": b"y"}}
    assert repo.commit_and_push(f, "m", push=True)["pushed"]
    assert repo.fetch() is True and repo.read_tree() == f


def test_remove_drops_a_file_or_symlink_at_the_slug_path(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "first", push=True)
    c = clone(tmp_path, remote)
    (c / "challenges/f").write_bytes(b"file")
    (c / "challenges/l").symlink_to("/etc/passwd")
    git("add", "-A", cwd=c)
    git("commit", "-m", "f and l", cwd=c)
    git("push", "origin", "main", cwd=c)
    r = repo.commit_and_push(folders(), "second", push=True, remove=["f", "l"])
    assert r["error"] is None and r["pushed"]
    assert git("ls-tree", "-r", "--name-only", "main", cwd=remote).split() == ["challenges/c1/challenge.yml",
                                                                             "challenges/c1/src/index.php"]


def test_read_tree_ignores_gitattributes(tmp_path, remote):
    # git archive would drop c1 (export-ignore) and expand $Format$ in c2 (export-subst)
    f = {"c1": {"challenge.yml": b"slug: c1\n", ".gitattributes": b"* export-ignore\n", "x.txt": b"x"},
         "c2": {"challenge.yml": b"slug: c2\n", ".gitattributes": b"a.txt export-subst\n", "a.txt": b"$Format:%H$\n"}}
    repo = repo_for(tmp_path, remote)
    assert repo.commit_and_push(f, "m", push=True)["pushed"]
    assert repo.fetch() is True and repo.read_tree() == f


def test_read_tree_caps_count_and_size(tmp_path, remote, monkeypatch):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "m", push=True)  # two files, 10 bytes
    assert repo.fetch() is True
    monkeypatch.setattr(archive_util, "MAX_TOTAL", 9)
    with pytest.raises(GitError, match="too large"):
        repo.read_tree()
    monkeypatch.setattr(archive_util, "MAX_TOTAL", 10)
    monkeypatch.setattr(archive_util, "MAX_MEMBERS", 1)
    with pytest.raises(GitError, match="too many files"):
        repo.read_tree()


def test_read_tree_missing_blob_is_a_git_error(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "m", push=True)
    work = tmp_path / "work"

    def mktree(line):
        return subprocess.run(["git", "mktree", "--missing"], cwd=work, input=line, check=True,
                              capture_output=True, text=True).stdout.strip()

    tree = mktree(f"100644 blob {'1' * 40}\tx\n")  # ls-tree -l prints BAD as its size
    for name in ("c1", "challenges"):
        tree = mktree(f"040000 tree {tree}\t{name}\n")
    commit = git("-c", "user.name=x", "-c", "user.email=x@x", "commit-tree", tree, "-m", "m", cwd=work).strip()
    git("update-ref", "refs/remotes/origin/main", commit, cwd=work)
    with pytest.raises(GitError, match="cannot read"):
        repo.read_tree()



def mktree(work, lines):
    return subprocess.run(["git", "mktree"], cwd=work, input=lines, check=True, capture_output=True, text=True).stdout.strip()


def test_read_tree_stops_at_too_many_entries_while_listing(tmp_path, remote, monkeypatch):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "m", push=True)
    assert repo.fetch() is True
    monkeypatch.setattr(archive_util, "MAX_MEMBERS", 1)
    # entries read_tree would skip (files directly under dir) still count toward the cap
    work = tmp_path / "work"
    inner = git("rev-parse", "refs/remotes/origin/main:challenges", cwd=work).strip()
    blob = git("rev-parse", "refs/remotes/origin/main:challenges/c1/challenge.yml", cwd=work).strip()
    tree = mktree(work, f"040000 tree {inner}\tc1\n" + "".join(f"100644 blob {blob}\tf{i}\n" for i in range(5)))
    top = mktree(work, f"040000 tree {tree}\tchallenges\n")
    commit = git("-c", "user.name=x", "-c", "user.email=x@x", "commit-tree", top, "-m", "m", cwd=work).strip()
    git("update-ref", "refs/remotes/origin/main", commit, cwd=work)
    with pytest.raises(GitError, match="too many files"):
        repo.read_tree()


def test_export_skips_hfs_ignorable_git_aliases(tmp_path, remote):
    f = {"c1": {"challenge.yml": b"slug: c1\n", ".g\u200cit/config": b"x", "a/.\ufeffgit/b": b"y", "ok.txt": b"z"}}
    r = repo_for(tmp_path, remote).commit_and_push(f, "m", push=True)
    assert r["error"] is None and r["skipped"] == ["c1/.g\u200cit/config", "c1/a/.\ufeffgit/b"]


@pytest.mark.parametrize("bad", ["a/.git", "a//b", "challenges\n", "a/./b", "../x", "a/..", "/a", "a/.GIT./b"])
def test_dir_with_unstorable_segments_is_rejected(tmp_path, remote, bad):
    with pytest.raises(GitError, match="invalid git dir"):
        repo_for(tmp_path, remote, dir=bad)


def test_init_removes_an_old_checkout(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "m", push=True)
    work = tmp_path / "work"
    (work / "challenges/c1/.git").mkdir(parents=True)
    (work / "stray.txt").write_text("x")
    repo.fetch()
    assert [p.name for p in work.iterdir()] == [".git"]


def test_failed_export_removes_fast_import_crash_reports(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "m", push=True)
    crash = tmp_path / "work/.git/fast_import_crash_123"
    crash.write_text("x")
    repo.s["author_name"] = ""  # an empty ident name makes `git var` fail
    assert repo.commit_and_push(folders(b"b"), "m3", push=True)["error"]
    assert not crash.exists()


def test_read_tree_fails_when_ls_tree_fails(tmp_path, remote):
    repo = repo_for(tmp_path, remote)
    repo.commit_and_push(folders(), "m", push=True)
    work = tmp_path / "work"
    top = subprocess.run(["git", "mktree", "--missing"], cwd=work, input=f"040000 tree {'1' * 40}\tchallenges\n",
                         check=True, capture_output=True, text=True).stdout.strip()
    commit = git("-c", "user.name=x", "-c", "user.email=x@x", "commit-tree", top, "-m", "m", cwd=work).strip()
    git("update-ref", "refs/remotes/origin/main", commit, cwd=work)
    with pytest.raises(GitError, match="unusable repository content"):
        repo.read_tree()
