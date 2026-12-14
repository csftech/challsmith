import pytest
from pydantic import ValidationError

from app.schemas import challenge_schema

SPEC = """\
slug: php-strcmp
name: strcmp 的陷阱
category: Web
tags: [php, type-juggling]
description: |
  （Markdown）
value: 100
template: php
scenario: single          # single 或 multi
flag: php_strcmp_array
instance:
  timeout: 3600           # 秒，instance 存活時間
  mana: 0
services:
  - name: app
    port: 80
    entry: true
visible: true
""".encode()

MULTI = """slug: mounted
name: mounted
category: Web
value: 100
scenario: multi
flag: f
services:
  - name: web
    port: 80
    entry: true
    mount: php:/app
  - name: php
""".encode()


def test_yaml_roundtrip():
    meta = challenge_schema.parse_challenge_yml(SPEC)
    out = challenge_schema.dump_challenge_yml(meta)
    assert challenge_schema.parse_challenge_yml(out) == meta
    assert challenge_schema.dump_challenge_yml(meta) == out
    assert b"flag_prefix: CTF" in out and b"memory: 256m" in out


def _svc(**kw):
    return {"name": "app", "port": 80, **kw}


@pytest.mark.parametrize("patch", [
    {"slug": "Bad_Slug"},
    {"scenario": "multi", "services": [_svc(entry=True), _svc(name="b", entry=True)]},
    {"scenario": "multi", "services": [_svc(entry=True, port=None)]},
    {"services": [_svc(entry=True), _svc(name="b")]},
    {"instance": {"memory": "256"}},
    {"slug": "abc\n"},
    {"instance": {"memory": "256m\n"}},
    {"scenario": "multi", "services": [_svc(entry=True), _svc(name="b", image="--help")]},
    {"scenario": "multi", "services": [_svc(entry=True), _svc(name="b", image="nginx x")]},
    {"scenario": "multi", "services": [_svc(entry=True), _svc(name="b", image="nginx\n")]},
])
def test_validation_errors(patch):
    meta = challenge_schema.parse_challenge_yml(SPEC).model_dump(mode="json") | patch
    with pytest.raises(ValueError):
        challenge_schema.ChallengeMeta.model_validate(meta)


@pytest.mark.parametrize("p", ["../x", "/etc/passwd", "a/../../b", "a\\b", ""])
def test_safe_relpath_rejects(p):
    with pytest.raises(ValueError):
        challenge_schema.safe_relpath(p)


def test_safe_relpath_normalizes():
    assert challenge_schema.safe_relpath("services/app/./index.php") == "services/app/index.php"


def test_folder_roundtrip_and_missing_yml():
    meta = challenge_schema.parse_challenge_yml(SPEC)
    folder = challenge_schema.to_folder(meta, {"services/app/index.php": b"x"})
    assert challenge_schema.from_folder(folder) == (meta, {"services/app/index.php": b"x"})
    with pytest.raises(ValueError):
        challenge_schema.from_folder({"a": b""})


def test_instance_defaults_and_zero_mana_is_valid():
    meta = challenge_schema.ChallengeMeta.model_validate({"slug": "a", "name": "A", "category": "w", "value": 100, "scenario": "single",
                                                          "flag": "f", "services": [{"name": "app", "port": 80, "entry": True}]})
    assert meta.instance.mana == 0
    assert meta.instance.timeout == 600
    assert challenge_schema.InstanceSpec(mana=0).mana == 0


def test_shared_defaults_false_and_needs_folder_service():
    assert challenge_schema.ServiceSpec(name="a").shared is False
    with pytest.raises(ValidationError, match="shared"):
        challenge_schema.ServiceSpec(name="a", image="mariadb:lts", shared=True)


def test_dump_omits_shared_false():
    meta = challenge_schema.parse_challenge_yml(SPEC)
    assert b"shared" not in challenge_schema.dump_challenge_yml(meta)
    meta.services[0].shared = True
    out = challenge_schema.dump_challenge_yml(meta)
    assert b"shared: true" in out
    assert challenge_schema.parse_challenge_yml(out) == meta


def _segs(*sizes):
    return "/".join("a" * n for n in sizes)


@pytest.mark.parametrize("p", [
    "a" * 255,
    "/".join(["a"] * 32),
    _segs(255, 255, 255, 254, 1),  # exactly 1024 bytes
    "é" * 127,  # 254 bytes
])
def test_safe_relpath_accepts_at_limits(p):
    assert challenge_schema.safe_relpath(p) == p


@pytest.mark.parametrize("p", [
    "a" * 256,
    "é" * 128,  # 256 bytes
    "/".join(["a"] * 33),
    _segs(255, 255, 255, 254, 2),  # 1025 bytes
    "a\nb",
    "a\rb",
    "a\x1fb",
    "a\x7fb",
    "a\u202eb",
    "a\u2066b",
])
def test_safe_relpath_rejects_limits_and_controls(p):
    with pytest.raises(ValueError):
        challenge_schema.safe_relpath(p)


def test_path_clashes():
    pc = challenge_schema.path_clashes
    assert pc(["shared/a", "shared/ab", "x/y"]) == []
    assert pc(["shared/a", "shared/a/b", "shared/a/b/c", "z"]) == ["shared/a", "shared/a/b"]
    assert pc(["b", "a", "a/x", "b/y/z"]) == ["a", "b"]
    assert pc([]) == []


def test_mount_roundtrip():
    meta = challenge_schema.parse_challenge_yml(MULTI)
    out = challenge_schema.dump_challenge_yml(meta)
    assert b"mount: php:/app" in out
    assert challenge_schema.parse_challenge_yml(out) == meta


def test_mount_mode():
    assert challenge_schema.ServiceSpec(name="db", mount="php:/app:rw").mount == "php:/app:rw"
    assert challenge_schema.ServiceSpec(name="web", mount="php:/app:ro").mount == "php:/app"
    assert challenge_schema.ServiceSpec(name="web", mount="php:/app").mount == "php:/app"


def test_mount_rw_roundtrip():
    meta = challenge_schema.parse_challenge_yml(MULTI).model_dump(mode="json")
    meta["services"][0]["mount"] = "php:/app:rw"
    meta = challenge_schema.ChallengeMeta.model_validate(meta)
    out = challenge_schema.dump_challenge_yml(meta)
    assert b"mount: php:/app:rw" in out
    assert challenge_schema.parse_challenge_yml(out) == meta


def test_dump_omits_mount_none():
    assert b"mount" not in challenge_schema.dump_challenge_yml(challenge_schema.parse_challenge_yml(SPEC))


@pytest.mark.parametrize("m", ["php:app", "php:/", "php:/a/../b", "php:/a/./b", "php:/app/",
                               "php:/app:xx", "php:/app:rw:x", "php:/app:", "php:/app:RW", "php:/a b",
                               "php", "PHP:/app", ":/app", "php:/a..b", "php://app"])
def test_mount_rejects_bad_format(m):
    with pytest.raises(ValidationError, match="mount .*clean absolute path"):
        challenge_schema.ServiceSpec(name="web", mount=m)


def test_mount_accepts_dot_segments():
    assert challenge_schema.ServiceSpec(name="web", mount="php:/app/.well-known").mount == "php:/app/.well-known"


@pytest.mark.parametrize("case", ["missing source", "self", "chain", "chain rw", "single"])
def test_mount_rejects_bad_source(case):
    meta = challenge_schema.parse_challenge_yml(MULTI).model_dump(mode="json")
    web, php = meta["services"]
    if case == "missing source":
        web["mount"] = "nope:/app"
    elif case == "self":
        web["mount"] = "web:/app"
    elif case == "chain":
        php["mount"] = "web:/app"
    elif case == "chain rw":
        php["mount"] = "web:/app:rw"
    else:
        meta |= {"scenario": "single", "services": [web]}
        web["mount"] = "php:/app"
    with pytest.raises(ValidationError, match="mount"):
        challenge_schema.ChallengeMeta.model_validate(meta)
