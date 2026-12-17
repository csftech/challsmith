from app.core.config import get_settings


def test_proxy_is_empty_without_files(proxy_files):
    s = proxy_files(get_settings())
    assert (s.upstream_http_proxy, s.upstream_https_proxy, s.upstream_no_proxy) == ("", "", "")
    assert s.proxy_env == {"http_proxy": "", "https_proxy": "", "no_proxy": ""}


def test_proxy_is_read_from_the_files(proxy_files):
    s = proxy_files(get_settings(), upstream_http_proxy="http://p:1", upstream_https_proxy="http://p:2",
                    upstream_no_proxy="a.example,b.example")
    assert s.proxy_env == {"http_proxy": "http://p:1", "https_proxy": "http://p:2", "no_proxy": "a.example,b.example"}


def test_proxy_value_is_stripped(proxy_files):
    s = proxy_files(get_settings(), upstream_https_proxy="  http://p:2 \n")
    assert s.upstream_https_proxy == "http://p:2"


def test_proxy_is_read_again_on_every_use(proxy_files, tmp_path):
    s = proxy_files(get_settings(), upstream_https_proxy="http://old:1")
    assert s.upstream_https_proxy == "http://old:1"
    (tmp_path / "upstream_https_proxy").write_text("http://new:2")
    assert s.upstream_https_proxy == "http://new:2"
    (tmp_path / "upstream_https_proxy").unlink()
    assert s.upstream_https_proxy == ""
