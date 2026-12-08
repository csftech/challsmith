import os
import tempfile
from pathlib import Path


def write_atomic(path: Path, text: str) -> None:
    # temp file in the same directory plus rename, so a reader never sees half a file
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except BaseException:
        os.unlink(tmp_path)
        raise
