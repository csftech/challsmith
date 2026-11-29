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
    out = nexus_util.render({"NEXUS_APK_URL": "https://n.example/repository/alpine"}, ("a@b", "p:w/%"))
    assert out["nexus_apk"] == "https://a%40b:p%3Aw%2F%25@n.example/repository/alpine"


@pytest.mark.parametrize("url", ["https://n.example:8443/repository/npm/", "https://n.example:8443/repository/npm"])
def test_npmrc_login_per_registry(url):
    # npm drops a login inside the registry URL for tarballs; the nerf-dart _auth covers metadata and tarballs
    out = nexus_util.render({"NEXUS_NPM_URL": url}, ("a@b", "p:w"))
    assert out["npmrc"] == f"registry={url}\n//n.example:8443/repository/npm/:_auth=YUBiOnA6dw==\n"
    assert nexus_util.render({"NEXUS_NPM_URL": url}, None)["npmrc"] == f"registry={url}\n"


def test_apk_root_without_trailing_slash():
    out = nexus_util.render({"NEXUS_APK_URL": "https://n.example/repository/alpine/"}, ("u", "p"))
    assert out["nexus_apk"] == "https://u:p@n.example/repository/alpine"


def test_netrc_keeps_raw_password():
    out = nexus_util.render({"NEXUS_GOPROXY": "https://n.example/repository/go/"}, ("u", "p:w%"))
    assert out["go_netrc"] == "machine n.example login u password p:w%\n"


def test_pip_conf_trusts_plain_http_host():
    out = nexus_util.render({"NEXUS_PYPI_URL": "http://n.example:8081/repository/pypi/simple"}, ("u", "p"))
    assert out["pip_conf"] == ("[global]\nindex-url = http://u:p@n.example:8081/repository/pypi/simple\n"
                               "trusted-host = n.example:8081\n")


@pytest.mark.parametrize("password", ["p w", "p#w", "p\tw"])
def test_netrc_rejects_unrepresentable_password(password):
    # Go's netrc parser has no quoting: whitespace splits tokens and '#' starts a comment.
    with pytest.raises(ValueError):
        nexus_util.render({"NEXUS_GOPROXY": "https://n.example/go"}, ("u", password))


def test_go_env_prefers_nexus():
    assert nexus_util.go_env({"NEXUS_GOPROXY": "a", "GOPROXY": "b", "GOSUMDB": "c"}) == {"GOPROXY": "a", "GOSUMDB": "c"}


def test_read_credentials_crlf_and_spaces(tmp_path):
    f = tmp_path / "c"
    f.write_bytes(b"NEXUS_USER = u\r\nNEXUS_PASSWORD=p \r\n")
    assert nexus_util.read_credentials(f) == ("u", "p")


def test_read_credentials_strips_one_pair_of_quotes(tmp_path):
    f = tmp_path / "c"
    f.write_text("NEXUS_USER=\"u\"\nNEXUS_PASSWORD='\"p@ss\"'\n")
    assert nexus_util.read_credentials(f) == ("u", '"p@ss"')
    f.write_text("NEXUS_USER='u\"\nNEXUS_PASSWORD='\n")
    assert nexus_util.read_credentials(f) == ("'u\"", "'")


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
    f.write_text("NEXUS_PASSWORD=Sup3rS3cret\n")
    r = subprocess.run([sys.executable, str(CLI), str(tmp_path / "out"), str(f)], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode != 0
    assert "NEXUS_USER" in r.stderr
    assert "Sup3rS3cret" not in r.stdout + r.stderr


def test_netrc_ignores_legacy_goproxy():
    assert nexus_util.render({"GOPROXY": "https://goproxy.io,direct"}, ("u", "p"))["go_netrc"] == ""


def test_netrc_takes_first_entry_of_list():
    out = nexus_util.render({"NEXUS_GOPROXY": "https://n.example:8443/repository/go/,direct"}, ("u", "p"))
    assert out["go_netrc"] == "machine n.example:8443 login u password p\n"  # Go matches host:port
    assert nexus_util.render({"NEXUS_GOPROXY": "off"}, ("u", "p"))["go_netrc"] == ""


@pytest.mark.parametrize("url", ["n.example/simple", "https://x:secretpw@n.example/simple"])
def test_bad_url_raises_without_echo(url):
    with pytest.raises(ValueError, match="NEXUS_PYPI_URL") as e:
        nexus_util.render({"NEXUS_PYPI_URL": url}, ("u", "p"))
    assert "secretpw" not in str(e.value) and "n.example" not in str(e.value)


def test_read_credentials_bom(tmp_path):
    f = tmp_path / "c"
    f.write_bytes(b"\xef\xbb\xbfNEXUS_USER=u\nNEXUS_PASSWORD=p\n")
    assert nexus_util.read_credentials(f) == ("u", "p")


def test_write_secrets_tightens_existing_file(tmp_path):
    (tmp_path / "npmrc").write_text("old")
    (tmp_path / "npmrc").chmod(0o644)
    nexus_util.write_secrets(tmp_path, {}, None)
    assert (tmp_path / "npmrc").stat().st_mode & 0o777 == 0o600


def test_apk_nexus_lines_skip_the_logfile():
    # apk writes its repository URLs, login included, to /var/log/apk.log unless --no-logfile
    lines = [line for f in Path(__file__).parents[1].rglob("Dockerfile") for line in f.read_text().splitlines()
             if '-X "$NEXUS_APK' in line]
    assert len(lines) >= 2
    assert all("--no-logfile" in line for line in lines), lines
