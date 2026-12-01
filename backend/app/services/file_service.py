from sqlalchemy.orm import Session

from app.schemas.file_schema import MoveBody
from app.services import challenge_service
from app.services.errors import BadRequest, Conflict, NotFound


def entry_files(files: dict[str, bytes], path: str) -> list[str]:
    """The file itself, or every file under the folder `path` (sorted)."""
    if path in files:
        return [path]
    found = sorted(f for f in files if f.startswith(path + "/"))
    if not found:
        raise NotFound("file not found", code="file_not_found")
    return found


def _ancestors(path: str):
    parts = path.split("/")
    return ("/".join(parts[:i]) for i in range(1, len(parts)))


def move(db: Session, slug: str, body: MoveBody) -> list[str]:
    ch, meta, files = challenge_service.load_challenge(db, slug)
    pairs: list[tuple[str, str]] = []  # (source file, target file)
    for item in body.items:
        src = challenge_service.service_path(meta, item.src, need_rest=False)
        if src == "shared" or (src.startswith("services/") and src.count("/") == 1):
            raise BadRequest("cannot move a root folder", code="invalid_move")
        found = entry_files(files, src)
        dst = challenge_service.service_path(meta, item.dst, need_rest=True)
        if dst == src or dst.startswith(src + "/"):
            raise BadRequest("cannot move onto or into itself", code="invalid_move")
        pairs += [(f, dst + f[len(src):]) for f in found]
    targets = [t for _, t in pairs]
    if len(set(targets)) != len(targets):
        raise BadRequest("two sources share one target", code="invalid_move")
    moved = set() if body.mode == "copy" else {s for s, _ in pairs}
    kept = set(files) - moved
    # a path must not be both a file and a folder
    everything = kept | set(targets)
    folders = {a for p in everything for a in _ancestors(p)}
    if any(t in folders or any(a in everything for a in _ancestors(t)) for t in targets):
        raise BadRequest("file and folder share a name", code="invalid_move")
    if not body.overwrite:
        clashes = sorted(t for t in targets if t in kept)
        if clashes:
            raise Conflict({"conflicts": clashes}, code="file_conflict")
    put = {t: files[s] for s, t in pairs}
    challenge_service.put_files(db, ch, put, sorted(moved - set(targets)))
    return sorted(put)
