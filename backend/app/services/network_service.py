import ipaddress
from pathlib import Path

from app.core.config import get_settings
from app.services.errors import BadRequest
from app.utils import file_util

DEFAULT_LISTEN = "0.0.0.0"


def _read(name: str) -> str:
    try:
        return (Path(get_settings().network_dir) / name).read_text().strip()
    except FileNotFoundError:
        return ""


def _usable_host_ip(text: str) -> str | None:
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError:
        return None
    if address.is_loopback or address.is_unspecified:
        return None
    return str(address)


def get_network() -> dict:
    # listen is returned as written, unvalidated, so the settings page shows a hand-edited bad value
    listen = _read("listen")
    if not listen:
        listen = DEFAULT_LISTEN
    return {"listen": listen, "host_ip": _usable_host_ip(_read("host-ip"))}


def put_network(listen: str) -> dict:
    listen = listen.strip()
    try:
        listen = str(ipaddress.IPv4Address(listen))
    except ValueError:
        raise BadRequest(f"listen address {listen!r} must be an IPv4 address, e.g. 0.0.0.0", code="invalid_listen")
    _write_listen(listen)
    return get_network()


def _write_listen(listen: str) -> None:
    file_util.write_atomic(Path(get_settings().network_dir) / "listen", f"{listen}\n")
