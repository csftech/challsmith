import posixpath

from sqlalchemy.orm import Session

from app.schemas import challenge_schema
from app.schemas.file_schema import MoveBody
from app.services import challenge_service
from app.services.errors import BadRequest, Conflict, NotFound
from app.utils import archive_util


def entry_files(files: dict[str, bytes], path: str) -> list[str]:
    """The file itself, or every file under the folder `path` (sorted)."""
    if path in files:
        return [path]
    found = sorted(f for f in files if f.startswith(path + "/"))
    if not found:
        raise NotFound("file not found", code="file_not_found")
    return found


def move(db: Session, slug: str, body: MoveBody) -> list[str]:
    ch, meta, files = challenge_service.load_challenge(db, slug, lock=True)
    pairs: list[tuple[str, str]] = []  # (source file, target file)
    srcs = [challenge_service.service_path(meta, i.src, need_rest=False) for i in body.items]
    if any(a == b or a.startswith(b + "/") for i, a in enumerate(srcs) for j, b in enumerate(srcs) if i != j):
        raise BadRequest("a source lies inside another source", code="invalid_move")
    for item in body.items:
        src = challenge_service.service_path(meta, item.src, need_rest=False)
        if src == "shared" or (src.startswith("services/") and src.count("/") == 1):
            raise BadRequest("cannot move a root folder", code="invalid_move")
        found = entry_files(files, src)
        dst = challenge_service.service_path(meta, item.dst, need_rest=True)
        if dst == src or dst.startswith(src + "/"):
            raise BadRequest("cannot move onto or into itself", code="invalid_move")
        pairs += [(f, dst + f[len(src):]) for f in found]
    targets = [challenge_service.service_path(meta, t, need_rest=True) for _, t in pairs]  # the composed paths obey the limits too
    pairs = [(s, t) for (s, _), t in zip(pairs, targets)]
    if len(set(targets)) != len(targets):
        raise BadRequest("two sources share one target", code="invalid_move")
    moved = set() if body.mode == "copy" else {s for s, _ in pairs}
    kept = set(files) - moved
    # a new path must not be both a file and a folder (clashes among existing paths are not ours)
    new = set(targets) - kept
    if any(c in new or any(n.startswith(c + "/") for n in new) for c in challenge_schema.path_clashes(kept | set(targets))):
        raise BadRequest("file and folder share a name", code="invalid_move")
    if not body.overwrite:
        clashes = sorted(t for t in targets if t in kept)
        if clashes:
            raise Conflict({"conflicts": clashes}, code="file_conflict")
    put = {t: files[s] for s, t in pairs}
    challenge_service.put_files(db, ch, put, sorted(moved - set(targets)))
    return sorted(put)


def _resolve(meta, files: dict[str, bytes], paths: list[str]) -> tuple[list[str], list[str]]:
    """(normalised entries, every file they reach, once each); raises before anything changes."""
    entries = [challenge_service.service_path(meta, p, need_rest=False) for p in paths]
    return entries, sorted({f for e in entries for f in entry_files(files, e)})


def delete(db: Session, slug: str, paths: list[str]) -> list[str]:
    ch, meta, files = challenge_service.load_challenge(db, slug, lock=True)
    _, found = _resolve(meta, files, paths)
    challenge_service.put_files(db, ch, None, found)
    return found


def archive(db: Session, slug: str, paths: list[str]) -> bytes:
    _, meta, files = challenge_service.load_challenge(db, slug)
    entries, found = _resolve(meta, files, paths)
    # strip the folder every entry sits in, so a lone folder downloads as "<folder>/..."
    parents = [posixpath.dirname(e) for e in entries]
    base = posixpath.commonpath(parents)
    cut = len(base) + 1 if base else 0
    return archive_util.make_zip({f[cut:]: files[f] for f in found})
