import re
from pathlib import Path
from urllib.parse import quote, unquote

from app.utils import nexus_util

SECRET_IDS = ("https_proxy", "no_proxy", "git_ssl_no_verify")

# RFC 3986: a letter, then letters, digits, "+", "-" or "."
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


def render(https_proxy: str, no_proxy: str, git_ssl_no_verify: str) -> dict[str, str]:
    # same rule as infra/ctfd/Dockerfile: only the exact word "true" disables TLS checks
    verify_off = "true" if git_ssl_no_verify.strip() == "true" else ""
    # a login in the proxy URL would be readable by every build step, so such a build connects directly
    build_proxy = "" if has_login(https_proxy) else https_proxy
    return {"https_proxy": build_proxy, "no_proxy": no_proxy, "git_ssl_no_verify": verify_off}


def write_secrets(out_dir: Path, https_proxy: str, no_proxy: str, git_ssl_no_verify: str) -> dict[str, Path]:
    return nexus_util.write_files(out_dir, render(https_proxy, no_proxy, git_ssl_no_verify))


def _split_login(proxy_url: str) -> tuple[str, bool]:
    """The login of a proxy URL (everything before the last "@") and whether there is an "@" at all."""
    # by hand, not urlsplit: urlsplit raises on some non-ASCII logins (quoting the login in its message) and stops
    # at a raw "#", "/" or "?" in the password. The login of a proxy URL has no path, so it ends at the last "@".
    authority = _SCHEME.sub("", proxy_url, count=1)
    login, at, _ = authority.rpartition("@")
    return login, bool(at)


def has_login(proxy_url: str) -> bool:
    """Whether a proxy URL carries a login. A user name alone counts."""
    return _split_login(proxy_url)[1]


def login_forms(proxy_url: str) -> set[str]:
    """Every way the password of a proxy URL can show up in build output. The user name is not included."""
    login, at = _split_login(proxy_url)
    user, colon, raw_password = login.partition(":")
    if not (at and colon and raw_password):
        return set()
    password = unquote(raw_password)
    forms = {raw_password, password, quote(password, safe=""), nexus_util.basic_auth((unquote(user), password))}
    forms.discard("")
    return forms
