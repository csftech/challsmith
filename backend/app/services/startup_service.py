from pathlib import Path

from app.core.config import get_settings
from app.services.errors import BadRequest
from app.utils import file_util

DEFAULT_WAIT_SECONDS = 30
# Republishing updates every running instance inside one CTFd PATCH that the backend waits on for
# at most 300 s, so keep this well below that.
MAX_WAIT_SECONDS = 120
FILE_NAME = "wait-timeout"


def _wait_file() -> Path:
    return Path(get_settings().network_dir) / FILE_NAME


# The same rule is mirrored in infra/scenarios/internal/scenario/wait.go (ReadWait) and frontend/lib/startup.ts.
def _parse_wait(text: str) -> int | None:
    text = text.strip()
    # isascii: str.isdigit() also accepts characters like superscript digits
    if not (text.isascii() and text.isdigit()):
        return None
    # a longer string can never be in range, and int() refuses very long digit strings
    if len(text) > len(str(MAX_WAIT_SECONDS)):
        return None
    seconds = int(text)
    if seconds > MAX_WAIT_SECONDS:
        return None
    return seconds


def get_instance_start() -> dict:
    try:
        seconds = _parse_wait(_wait_file().read_text(encoding="ascii"))
    except (OSError, ValueError):
        # missing, unreadable, a directory, or not ASCII text: all fall back to the default
        seconds = None
    if seconds is None:
        seconds = DEFAULT_WAIT_SECONDS
    return {"wait_seconds": seconds}


def put_instance_start(wait_seconds: int) -> dict:
    if not 0 <= wait_seconds <= MAX_WAIT_SECONDS:
        raise BadRequest(
            f"wait_seconds must be an integer from 0 to {MAX_WAIT_SECONDS}",
            code="invalid_wait_seconds",
        )
    file_util.write_atomic(_wait_file(), f"{wait_seconds}\n")
    return get_instance_start()
