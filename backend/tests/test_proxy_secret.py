import base64

import pytest

from app.utils import proxy_secret_util


def test_render_without_proxy_is_all_empty():
    assert proxy_secret_util.render("", "", "") == {i: "" for i in proxy_secret_util.SECRET_IDS}


def test_render_passes_proxy_and_no_proxy():
    assert proxy_secret_util.render("http://p.example:3128", "nexus.example", "") == {
        "https_proxy": "http://p.example:3128", "no_proxy": "nexus.example", "git_ssl_no_verify": ""}


@pytest.mark.parametrize("value, expected", [("true", "true"), (" true ", "true"), ("", ""), ("false", ""), ("1", ""), ("TRUE", "")])
def test_git_ssl_no_verify_only_for_exact_true(value, expected):
    assert proxy_secret_util.render("", "", value)["git_ssl_no_verify"] == expected


def test_write_secrets_files_are_private(tmp_path):
    paths = proxy_secret_util.write_secrets(tmp_path / "s", "http://p.example:3128", "", "true")
    assert set(paths) == set(proxy_secret_util.SECRET_IDS)
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in paths.values())
    assert paths["https_proxy"].read_text() == "http://p.example:3128" and paths["git_ssl_no_verify"].read_text() == "true"


@pytest.mark.parametrize("url", ["", "http://p.example:3128", "http://user@p.example:3128"])
def test_login_forms_without_password(url):
    assert proxy_secret_util.login_forms(url) == set()


def test_login_forms_with_password():
    forms = proxy_secret_util.login_forms("http://u%40x:p%40ss%3A1@p.example:3128")
    assert {"p%40ss%3A1", "p@ss:1", base64.b64encode(b"u@x:p@ss:1").decode()} <= forms
