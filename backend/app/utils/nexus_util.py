import base64
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote, urlsplit

SECRET_IDS = ("nexus_apk", "pip_conf", "npmrc", "go_netrc")


def read_credentials(path: Path) -> tuple[str, str] | None:
    if not path.is_file():
        return None
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            value = value.strip()
            # allow NEXUS_PASSWORD='p@ss' as in challsmith.env: drop one matching pair of quotes
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            values[key.strip()] = value
    for key in ("NEXUS_USER", "NEXUS_PASSWORD"):
        if not values.get(key):
            raise ValueError(f"{path}: {key} is missing or empty")
    return values["NEXUS_USER"], values["NEXUS_PASSWORD"]


def _with_creds(name: str, url: str, creds: tuple[str, str] | None) -> str:
    # never echo the URL in errors: it may contain a login
    scheme, sep, rest = url.partition("://")
    if not sep or not scheme or not rest:
        raise ValueError(f"{name} must be a full URL such as https://host/path")
    if "@" in rest.split("/", 1)[0]:
        raise ValueError(f"{name} must not contain a login; put it in nexus.credentials")
    if not creds:
        return url
    user, password = (quote(c, safe="") for c in creds)
    return f"{scheme}{sep}{user}:{password}@{rest}"


def _netrc(env: Mapping[str, str], creds: tuple[str, str] | None) -> str:
    go = env.get("NEXUS_GOPROXY")  # the login is Nexus's: never attach it to a legacy GOPROXY host
    if not creds or not go:
        return ""
    # Go matches netrc machines against host[:port] of the https URL, so keep the port
    host = urlsplit(go.replace("|", ",").split(",")[0].strip()).netloc
    if not host:
        return ""
    # Go's netrc parser splits on whitespace and treats # as a comment, with no quoting.
    if any(ch.isspace() or ch == "#" for c in creds for ch in c):
        raise ValueError("Nexus user/password for the Go netrc must not contain whitespace or '#'")
    return f"machine {host} login {creds[0]} password {creds[1]}\n"


def _pip_conf(pypi: str, creds: tuple[str, str] | None) -> str:
    conf = f"[global]\nindex-url = {_with_creds('NEXUS_PYPI_URL', pypi, creds)}\n"
    parts = urlsplit(pypi)
    # pip ignores a plain-http index unless its host is trusted
    return conf + f"trusted-host = {parts.netloc}\n" if parts.scheme == "http" else conf


def basic_auth(creds: tuple[str, str]) -> str:
    return base64.b64encode(f"{creds[0]}:{creds[1]}".encode()).decode()


def _npmrc(npm: str, creds: tuple[str, str] | None) -> str:
    conf = f"registry={_with_creds('NEXUS_NPM_URL', npm, None)}\n"
    if not creds:
        return conf
    # npm ignores a login inside the registry URL for tarballs, so give it per registry ("nerf dart" key)
    parts = urlsplit(npm)
    return conf + f"//{parts.netloc}{parts.path.rstrip('/')}/:_auth={basic_auth(creds)}\n"


def render(env: Mapping[str, str], creds: tuple[str, str] | None) -> dict[str, str]:
    apk, pypi, npm = (env.get(k) or "" for k in ("NEXUS_APK_URL", "NEXUS_PYPI_URL", "NEXUS_NPM_URL"))
    return {
        "nexus_apk": _with_creds("NEXUS_APK_URL", apk.rstrip("/"), creds) if apk else "",
        "pip_conf": _pip_conf(pypi, creds) if pypi else "",
        "npmrc": _npmrc(npm, creds) if npm else "",
        "go_netrc": _netrc(env, creds),
    }


def write_secrets(out_dir: Path, env: Mapping[str, str], creds: tuple[str, str] | None) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for sid, content in render(env, creds).items():
        path = out_dir / sid
        # create 0600 up front so the content is never briefly world-readable
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)  # tighten a pre-existing file before the content goes in
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        paths[sid] = path
    return paths


def go_env(env: Mapping[str, str]) -> dict[str, str]:
    out = {}
    for name in ("GOPROXY", "GOSUMDB"):
        value = env.get(f"NEXUS_{name}") or env.get(name)
        if value:
            out[name] = value
    return out


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print("usage: nexus_util.py <out_dir> [<credentials_file>]", file=sys.stderr)
        return 2
    try:
        creds = read_credentials(Path(argv[2])) if len(argv) == 3 else None
        write_secrets(Path(argv[1]), os.environ, creds)
    except ValueError as e:
        print(f"nexus_util: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
