from urllib.parse import urlparse

from conftest import WEB, check, get_until, start_instance, submit

SCENARIO = "registry:5000/challsmith/scenarios/single:v1"
HELLO_PHP = {"image": "localhost:5000/challsmith/examples/hello-php:test",
             "port": "80", "flag": "hello_php"}


def test_two_users_get_distinct_working_flags(admin, register_user, create_challenge):
    cid = create_challenge("hello-php", SCENARIO, HELLO_PHP)
    alice, bob = register_user("alice"), register_user("bob")
    url_a, url_b = start_instance(alice, cid), start_instance(bob, cid)
    flag_a = get_until(url_a + "/?give=1", "APS{").strip()
    flag_b = get_until(url_b + "/?give=1", "APS{").strip()
    assert flag_a.startswith("APS{") and flag_b.startswith("APS{")
    assert flag_a != flag_b
    assert submit(bob, cid, flag_a) == "incorrect"
    assert submit(alice, cid, flag_a) == "correct"


def listeners(path):
    """Return (local address as hex text, port) for every LISTEN socket in a /proc/net/tcp* file."""
    out = []
    with open(path) as f:
        for line in f.readlines()[1:]:
            local, state = line.split()[1], line.split()[3]
            if state == "0A":
                ip, port = local.split(":")
                out.append((ip, int(port, 16)))
    return out


def instance_listen_addresses(port):
    """IPv4 listen addresses (hex) of a port, and whether it also listens on IPv6."""
    # The test container uses the host network, so /proc/net is the host's.
    v4 = {ip for ip, lp in listeners("/proc/net/tcp") if lp == port}
    v6 = [ip for ip, lp in listeners("/proc/net/tcp6") if lp == port]
    return v4, v6


def test_instance_listen_address(admin, register_user, create_challenge, web):
    network_url = WEB + "/api/settings/network"
    original = check(web.get(network_url))
    assert original["listen"] == "0.0.0.0", (
        f"this test assumes the default listen address 0.0.0.0, found {original['listen']!r}")
    assert original["host_ip"], "this test needs the boot-time VM IP in host_ip, found none"

    cid = create_challenge("hello-php-ports", SCENARIO, HELLO_PHP)
    url = start_instance(register_user("carol"), cid)
    assert urlparse(url).hostname == original["host_ip"], (
        f"expected the connection info host to be {original['host_ip']}, got {url}")
    v4, v6 = instance_listen_addresses(urlparse(url).port)
    assert v4 == {"00000000"}, f"expected IPv4 listeners {{'00000000'}}, got {v4 or 'none'}"
    assert not v6, "expected no IPv6 listener on the instance port"

    for p in (8000, 5000, 3000):
        v4, v6 = instance_listen_addresses(p)
        assert v4 == {"0100007F"}, f"platform port {p}: expected IPv4 listeners {{'0100007F'}}, got {v4 or 'none'}"
        assert not v6, f"platform port {p} listens on IPv6"

    try:
        check(web.put(network_url, json={"listen": "127.0.0.1"}))
        url = start_instance(register_user("dave"), cid)
        assert urlparse(url).hostname == "localhost", f"expected the connection info host to be localhost, got {url}"
        v4, v6 = instance_listen_addresses(urlparse(url).port)
        assert v4 == {"0100007F"}, f"expected IPv4 listeners {{'0100007F'}}, got {v4 or 'none'}"
        assert not v6, "expected no IPv6 listener on the instance port"
    finally:
        check(web.put(network_url, json={"listen": original["listen"]}))
