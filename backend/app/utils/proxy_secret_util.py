from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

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
    if "://" not in proxy_url:
        # tools also take user:pass@proxy:3128, where urlsplit would read "user" as the scheme
        proxy_url = "http://" + proxy_url
    parts = urlsplit(proxy_url)
    if not parts.password:
        return set()
    user = unquote(parts.username or "")
    password = unquote(parts.password)
    forms = {parts.password, password, quote(password, safe=""), nexus_util.basic_auth((user, password))}
    forms.discard("")
    return forms
