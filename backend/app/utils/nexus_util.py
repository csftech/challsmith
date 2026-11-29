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
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    for key in ("NEXUS_USER", "NEXUS_PASSWORD"):
        if not values.get(key):
            raise ValueError(f"{path}: {key} is missing or empty")
    return values["NEXUS_USER"], values["NEXUS_PASSWORD"]


def _with_creds(url: str, creds: tuple[str, str] | None) -> str:
    if not creds:
        return url
    user, password = (quote(c, safe="") for c in creds)
    scheme, sep, rest = url.partition("://")
    return f"{scheme}{sep}{user}:{password}@{rest}"


def _netrc(env: Mapping[str, str], creds: tuple[str, str] | None) -> str:
    go = env.get("NEXUS_GOPROXY") or env.get("GOPROXY")
    if not creds or not go:
        return ""
    # Go's netrc parser splits on whitespace and treats # as a comment, with no quoting.
    if any(ch.isspace() or ch == "#" for c in creds for ch in c):
        raise ValueError("Nexus user/password for the Go netrc must not contain whitespace or '#'")
    return f"machine {urlsplit(go).hostname} login {creds[0]} password {creds[1]}\n"


def render(env: Mapping[str, str], creds: tuple[str, str] | None) -> dict[str, str]:
    apk, pypi, npm = (env.get(k) or "" for k in ("NEXUS_APK_URL", "NEXUS_PYPI_URL", "NEXUS_NPM_URL"))
    return {
        "nexus_apk": _with_creds(apk.rstrip("/"), creds) if apk else "",
        "pip_conf": f"[global]\nindex-url = {_with_creds(pypi, creds)}\n" if pypi else "",
        "npmrc": f"registry={_with_creds(npm, creds)}\n" if npm else "",
        "go_netrc": _netrc(env, creds),
    }


def write_secrets(out_dir: Path, env: Mapping[str, str], creds: tuple[str, str] | None) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for sid, content in render(env, creds).items():
        path = out_dir / sid
        # create 0600 up front so the content is never briefly world-readable
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        os.chmod(path, 0o600)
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
