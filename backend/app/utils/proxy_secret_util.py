from pathlib import Path
from urllib.parse import quote, unquote

from app.utils import nexus_util

SECRET_IDS = ("https_proxy", "no_proxy", "git_ssl_no_verify")


def render(https_proxy: str, no_proxy: str, git_ssl_no_verify: str) -> dict[str, str]:
    # same rule as infra/ctfd/Dockerfile: only the exact word "true" disables TLS checks
    verify_off = "true" if git_ssl_no_verify.strip() == "true" else ""
    return {"https_proxy": https_proxy, "no_proxy": no_proxy, "git_ssl_no_verify": verify_off}


def write_secrets(out_dir: Path, https_proxy: str, no_proxy: str, git_ssl_no_verify: str) -> dict[str, Path]:
    return nexus_util.write_files(out_dir, render(https_proxy, no_proxy, git_ssl_no_verify))


def login_forms(proxy_url: str) -> set[str]:
    """Every way the password of a proxy URL can show up in build output. The user name is not included."""
    # by hand, not urlsplit: urlsplit raises on some non-ASCII logins (quoting the login in its message) and stops
    # at a raw "#", "/" or "?" in the password. The login of a proxy URL has no path, so it ends at the last "@".
    authority = proxy_url.split("://", 1)[-1]
    login, at, _ = authority.rpartition("@")
    user, colon, raw_password = login.partition(":")
    if not (at and colon and raw_password):
        return set()
    password = unquote(raw_password)
    forms = {raw_password, password, quote(password, safe=""), nexus_util.basic_auth((unquote(user), password))}
    forms.discard("")
    return forms
