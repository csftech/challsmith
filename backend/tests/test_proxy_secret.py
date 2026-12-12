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
    # lowercase escapes, so the raw form differs from the re-quoted one (quote() writes %3A)
    forms = proxy_secret_util.login_forms("http://u%40x:p%40ss%3a1@p.example:3128")
    assert forms == {"p%40ss%3a1", "p@ss:1", "p%40ss%3A1", base64.b64encode(b"u@x:p@ss:1").decode()}


def test_login_forms_without_scheme():
    forms = proxy_secret_util.login_forms("u:s3cret@p.example:3128")
    assert forms == {"s3cret", base64.b64encode(b"u:s3cret").decode()}


@pytest.mark.parametrize("url, password", [
    ("http://u:pr0xy＠pw@p.example:3128", "pr0xy＠pw"),  # fullwidth @: urlsplit raises, quoting the login
    ("http://u:pr0xy#pw@p.example:3128", "pr0xy#pw"),  # raw #: urlsplit sees no login
    ("http://u:Pr0xy@pw#1@p.example:3128", "Pr0xy@pw#1"),  # raw @ and #: only "Pr0xy" would be found
    ("u:pw://x@p.example:3128", "pw://x"),  # no scheme, and "://" inside the password
    ("http://u:a/b?c@p.example:3128", "a/b?c"),  # raw / and ? in the password
])
def test_login_forms_cover_the_whole_password(url, password):
    assert password in proxy_secret_util.login_forms(url)


@pytest.mark.parametrize("url", ["http://u:pw@p.example:3128", "http://u@p.example:3128", "u:pw@p.example:3128",
                                 "u:pw://x@p.example:3128"])
def test_has_login(url):
    assert proxy_secret_util.has_login(url)


@pytest.mark.parametrize("url", ["http://p.example:3128", "p.example:3128", "http://p.example:3128/", ""])
def test_has_no_login(url):
    assert not proxy_secret_util.has_login(url)


def test_render_withholds_a_proxy_url_with_a_login():
    secrets = proxy_secret_util.render("http://u:pw@p.example:3128", "n.example", "true")
    assert secrets == {"https_proxy": "", "no_proxy": "n.example", "git_ssl_no_verify": "true"}


def test_render_passes_a_proxy_url_without_a_login():
    assert proxy_secret_util.render("http://p.example:3128", "", "")["https_proxy"] == "http://p.example:3128"

