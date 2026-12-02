import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from app.schemas import challenge_schema
from app.utils import archive_util

TIMEOUT = 120
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_PUSH_HINT = "push failed; use the backup archive (GET /backup) to move the challenges instead."
_SCRATCH = "refs/challsmith/export"  # fast-import needs a ref; only a changed tree moves the branch
# a .git segment, its NTFS/HFS aliases (any case, trailing dots or spaces, an NTFS ':' stream), or a control character
_UNSTORABLE = re.compile(r"(^|/)(\.git|git~1)[. ]*([/:]|$)|[\x00-\x1f\x7f]", re.IGNORECASE)
# zero-width, bidi and BOM characters that HFS+ ignores, so ".g<ZWNJ>it" is a .git alias there
_HFS_IGNORABLE = re.compile("[‌-‏‪-‮⁪-⁯﻿]")
_ASKPASS = '#!/bin/sh\ncase "$1" in\n  Username*) printf "%s\\n" "$CS_GIT_USERNAME" ;;\n  *) printf "%s\\n" "$CS_GIT_TOKEN" ;;\nesac\n'


class GitError(Exception):
    pass


def valid_ref(value: str) -> bool:
    return bool(_NAME.fullmatch(value)) and ".." not in value and not value.endswith(("/", ".lock"))


def valid_dir(value: str) -> bool:
    return valid_ref(value) and not any(s in ("", ".", "..") or _unstorable(s) for s in value.split("/"))


def _unstorable(path: str) -> bool:
    return bool(_UNSTORABLE.search(path) or _UNSTORABLE.search(_HFS_IGNORABLE.sub("", path)))


def _storable(folders: dict[str, dict[str, bytes]]) -> tuple[dict[str, dict[str, bytes]], list[str]]:
    """Drop the paths git cannot or must not store; returns the rest and the sorted `<slug>/<path>` dropped."""
    kept, skipped = {}, []
    for slug, folder in folders.items():
        ok = [p for p in folder if not _unstorable(p)]
        clash = challenge_schema.path_clashes(ok)
        # a file that is also a folder goes with everything under it; the generated challenge.yml always stays
        ok = [p for p in ok if p == "challenge.yml" or not any(p == c or p.startswith(c + "/") for c in clash)]
        kept[slug] = {p: folder[p] for p in ok}
        skipped += [f"{slug}/{p}" for p in folder if p not in kept[slug]]
    return kept, sorted(skipped)


class GitRepo:
    # one process, one worker: git operations are serialised across all instances
    lock = threading.RLock()

    def __init__(self, workdir: Path, settings: dict, proxy_env: dict):
        self.workdir = Path(workdir)
        self.s = settings
        self.home = self.workdir.with_name(self.workdir.name + "-home")
        self.proxy_env = proxy_env
        self.invalid: dict[str, str] = {}  # slug -> why read_tree skipped it
        for key, ok in (("branch", valid_ref), ("dir", valid_dir)):
            if not ok(settings[key]):
                raise GitError(f"invalid git {key}: {settings[key]!r}")

    @property
    def branch(self) -> str:
        return self.s["branch"]

    def _env(self) -> dict:
        askpass = self.home / "askpass.sh"
        if not askpass.exists():
            self.home.mkdir(parents=True, exist_ok=True)
            askpass.write_text(_ASKPASS)
            askpass.chmod(0o700)
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(self.home),
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "http:https:file",  # blocks ext:: and friends
            "GIT_ASKPASS": str(askpass),
            "CS_GIT_USERNAME": self.s.get("username") or "",
            "CS_GIT_TOKEN": self.s.get("token") or "",
            "GIT_AUTHOR_NAME": self.s["author_name"],
            "GIT_AUTHOR_EMAIL": self.s["author_email"],
            "GIT_COMMITTER_NAME": self.s["author_name"],
            "GIT_COMMITTER_EMAIL": self.s["author_email"],
        }
        return {**env, **{k: v for k, v in self.proxy_env.items() if v}}

    def _scrub(self, text: str) -> str:
        token = self.s.get("token")
        return text.replace(token, "***") if token else text

    def _run(self, *args: str, check: bool = True, input: bytes | None = None) -> subprocess.CompletedProcess:
        self.workdir.mkdir(parents=True, exist_ok=True)
        try:
            p = subprocess.run(["git", *args], cwd=self.workdir, env=self._env(), input=input, capture_output=True,
                               timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise GitError(f"git {args[0]} timed out after {TIMEOUT}s")
        if check and p.returncode != 0:
            out = self._scrub((p.stderr or p.stdout).decode(errors="replace").strip())
            raise GitError(f"git {args[0]} failed: {out}")
        return p

    def _init(self) -> None:
        if not (self.workdir / ".git").exists():
            self._run("init", "-q")
        # an old install's checkout left an index, maybe with gitlinks of challenge .git folders; nothing needs it now
        (self.workdir / ".git/index").unlink(missing_ok=True)
        # ... and a work tree, maybe with embedded .git folders; rmtree does not follow symlinks
        for entry in self.workdir.iterdir():
            if entry.name != ".git":
                shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
        self._run("symbolic-ref", "HEAD", f"refs/heads/{self.branch}")
        if self._run("remote", "get-url", "origin", check=False).returncode == 0:
            self._run("remote", "set-url", "origin", self.s["remote_url"])
        else:
            self._run("remote", "add", "origin", self.s["remote_url"])

    def fetch(self) -> bool:
        with self.lock:
            self._init()
            if not self._run("ls-remote", "--heads", "origin", f"refs/heads/{self.branch}").stdout.strip():
                # drop the tracking ref of an earlier fetch so read_tree cannot serve stale content
                self._run("update-ref", "-d", f"refs/remotes/origin/{self.branch}", check=False)
                return False
            # on-demand recursion would run git inside a .git an old checkout left in the work tree
            self._run("fetch", "-q", "--no-recurse-submodules", "origin",
                      f"+refs/heads/{self.branch}:refs/remotes/origin/{self.branch}")
            return True

    def _ls_tree(self, ref: str, d: str):
        """Yield the NUL-delimited records of `ls-tree -r -l` as they arrive, so a tree bomb never sits in memory."""
        p = subprocess.Popen(["git", "ls-tree", "-r", "-z", "-l", ref, "--", f"{d}/"], cwd=self.workdir,
                             env=self._env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            buf = b""
            while chunk := p.stdout.read(65536):
                *done, buf = (buf + chunk).split(b"\0")
                yield from done
            if buf:
                yield buf
            if p.wait() != 0:  # reached only when the listing ended by itself, not when a cap stopped it
                raise GitError("unusable repository content: " + self._scrub(p.stderr.read().decode(errors="replace").strip()))
        finally:
            p.kill()  # a no-op once it has exited; stops it when a cap was hit
            p.wait()
            p.stdout.close()
            p.stderr.close()

    def read_tree(self) -> dict[str, dict[str, bytes]]:
        with self.lock:
            ref, d = f"refs/remotes/origin/{self.branch}", self.s["dir"]
            if self._run("rev-parse", "--verify", "-q", ref, check=False).returncode != 0:
                return {}
            self.invalid = {}
            blobs = []  # (slug, relpath, sha, size)
            count = total = 0
            for entry in self._ls_tree(ref, d):
                meta, _, path = entry.decode(errors="replace").partition("\t")
                count += 1
                if count > archive_util.MAX_MEMBERS:
                    raise GitError("unusable repository content: too many files")
                if meta.split()[-1].isdigit():
                    total += int(meta.split()[-1])
                    if total > archive_util.MAX_TOTAL:
                        raise GitError("unusable repository content: too large")
                parts = path.removeprefix(d + "/").split("/", 1)
                if len(parts) != 2:
                    continue  # a file directly under dir, not a challenge folder
                mode, _, sha, size = meta.split()
                if mode not in ("100644", "100755"):  # a gitlink's size is "-": rejected here first
                    self.invalid[parts[0]] = f"unsupported entry (symlink or submodule): {path}"
                elif not size.isdigit():  # "BAD": the blob is missing
                    raise GitError(f"unusable repository content: cannot read {path}")
                else:
                    blobs.append((parts[0], parts[1], sha, int(size)))
            blobs = [b for b in blobs if b[0] not in self.invalid]
            if len(blobs) > archive_util.MAX_MEMBERS:
                raise GitError("unusable repository content: too many files")
            if sum(b[3] for b in blobs) > archive_util.MAX_TOTAL:
                raise GitError("unusable repository content: too large")
            # blobs as stored: git archive would apply export-ignore and export-subst from a challenge's .gitattributes
            data = self._run("cat-file", "--batch", input=b"".join(f"{b[2]}\n".encode() for b in blobs)).stdout
            out: dict[str, dict[str, bytes]] = {}
            pos = 0
            for slug, rel, sha, size in blobs:
                head = f"{sha} blob {size}\n".encode()
                if not data.startswith(head, pos):
                    raise GitError(f"unusable repository content: cannot read {d}/{slug}/{rel}")
                try:
                    rel = challenge_schema.safe_relpath(rel, limits=False)  # limits apply per slug in from_folder
                except ValueError as e:
                    raise GitError(f"unusable repository content: {e}")
                if rel in out.setdefault(slug, {}):
                    raise GitError(f"unusable repository content: duplicate path {d}/{slug}/{rel}")
                pos += len(head)
                out[slug][rel] = data[pos:pos + size]
                pos += size + 1  # the newline after each object
            return out

    def commit_and_push(self, folders: dict[str, dict[str, bytes]], message: str, push: bool,
                        remove: list[str] = ()) -> dict:
        with self.lock:
            try:
                return self._commit_and_push(folders, message, push, remove)
            except GitError as e:
                for crash in self.workdir.glob(".git/fast_import_crash_*"):
                    crash.unlink(missing_ok=True)
                return {"commit": None, "pushed": False, "error": str(e), "skipped": []}

    def _commit_and_push(self, folders, message, push, remove) -> dict:
        # plumbing only: a work tree would follow the remote's symlinks and run the hooks of a .git stored in a challenge
        d, ref = self.s["dir"], _SCRATCH.encode()
        parent = b""
        if self.fetch():
            parent = self._run("rev-parse", "--verify", f"refs/remotes/origin/{self.branch}").stdout.strip()
        folders, skipped = _storable(folders)
        ident = self._run("var", "GIT_COMMITTER_IDENT").stdout.strip()  # git drops the <, > and newlines of the settings
        msg = message.encode()
        stream = [b"reset %s\ncommit %s\ncommitter %s\ndata %d\n%s\n" % (ref, ref, ident, len(msg), msg)]
        if parent:
            stream.append(b"from %s\n" % parent)
        # renamed, deleted and exported challenges: the folder (or whatever the remote put there) goes first
        stream += [f"D {d}/{slug}\n".encode() for slug in sorted({*remove, *folders})]
        for slug, folder in folders.items():
            for rel, data in folder.items():  # never starts with a quote or holds a newline, so no quoting needed
                head = b"M 100644 inline %s\ndata %d\n" % (f"{d}/{slug}/{rel}".encode(), len(data))
                stream += [head, data, b"\n"]  # the content as is, not copied into a formatted string
        self._run("fast-import", "--quiet", "--force", input=b"".join(stream))
        if self._run("diff-tree", "--quiet", "--root", _SCRATCH, check=False).returncode == 0:  # same tree as the remote
            return {"commit": None, "pushed": False, "error": None, "skipped": skipped}
        sha = self._run("rev-parse", _SCRATCH).stdout.decode().strip()
        self._run("update-ref", f"refs/heads/{self.branch}", sha)
        if not push:
            return {"commit": sha, "pushed": False, "error": None, "skipped": skipped}
        p = self._run("push", "origin", f"{sha}:refs/heads/{self.branch}", check=False)
        if p.returncode != 0:
            out = self._scrub((p.stderr or p.stdout).decode(errors="replace").strip())
            return {"commit": sha, "pushed": False, "error": f"{out}\n{_PUSH_HINT}", "skipped": skipped}
        return {"commit": sha, "pushed": True, "error": None, "skipped": skipped}
