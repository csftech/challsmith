import subprocess
import sys
from pathlib import Path

import pytest

from app.utils import nexus_util

CLI = Path(nexus_util.__file__)


def test_no_config_all_empty():
    assert nexus_util.render({}, None) == {i: "" for i in nexus_util.SECRET_IDS}


def test_partial_config_leaves_others_empty():
    out = nexus_util.render({"NEXUS_PYPI_URL": "https://n.example/repository/pypi/simple"}, None)
    assert out["pip_conf"] == "[global]\nindex-url = https://n.example/repository/pypi/simple\n"
    assert [out[i] for i in ("nexus_apk", "npmrc", "go_netrc")] == ["", "", ""]


def test_credentials_are_url_encoded():
    out = nexus_util.render({"NEXUS_NPM_URL": "https://n.example/repository/npm/"}, ("a@b", "p:w/%"))
    assert out["npmrc"] == "registry=https://a%40b:p%3Aw%2F%25@n.example/repository/npm/\n"


def test_apk_root_without_trailing_slash():
    out = nexus_util.render({"NEXUS_APK_URL": "https://n.example/repository/alpine/"}, ("u", "p"))
    assert out["nexus_apk"] == "https://u:p@n.example/repository/alpine"


def test_netrc_keeps_raw_password():
    out = nexus_util.render({"NEXUS_GOPROXY": "https://n.example/repository/go/"}, ("u", "p:w%"))
    assert out["go_netrc"] == "machine n.example login u password p:w%\n"


@pytest.mark.parametrize("password", ["p w", "p#w", "p\tw"])
def test_netrc_rejects_unrepresentable_password(password):
    # Go's netrc parser has no quoting: whitespace splits tokens and '#' starts a comment.
    with pytest.raises(ValueError):
        nexus_util.render({"GOPROXY": "https://n.example/go"}, ("u", password))


def test_go_env_prefers_nexus():
    assert nexus_util.go_env({"NEXUS_GOPROXY": "a", "GOPROXY": "b", "GOSUMDB": "c"}) == {"GOPROXY": "a", "GOSUMDB": "c"}


def test_read_credentials_crlf_and_spaces(tmp_path):
    f = tmp_path / "c"
    f.write_bytes(b"NEXUS_USER = u\r\nNEXUS_PASSWORD=p \r\n")
    assert nexus_util.read_credentials(f) == ("u", "p")


def test_read_credentials_missing_key(tmp_path):
    f = tmp_path / "c"
    f.write_text("NEXUS_USER=u\n")
    with pytest.raises(ValueError, match="NEXUS_PASSWORD"):
        nexus_util.read_credentials(f)


def test_read_credentials_absent(tmp_path):
    assert nexus_util.read_credentials(tmp_path / "nope") is None


def test_write_secrets_writes_all_files(tmp_path):
    paths = nexus_util.write_secrets(tmp_path / "out", {}, None)
    assert set(paths) == set(nexus_util.SECRET_IDS)
    for p in paths.values():
        assert p.read_text() == ""
        assert p.stat().st_mode & 0o777 == 0o600


def test_cli_bad_credentials_exits_nonzero(tmp_path):
    f = tmp_path / "c"
    f.write_text("NEXUS_USER=u\nNEXUS_PASSWORD=\n")
    r = subprocess.run([sys.executable, str(CLI), str(tmp_path / "out"), str(f)], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode != 0
    assert "NEXUS_PASSWORD" in r.stderr
    assert "u" not in r.stdout
