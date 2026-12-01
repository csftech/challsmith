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


def test_yaml_roundtrip():
    meta = challenge_schema.parse_challenge_yml(SPEC)
    out = challenge_schema.dump_challenge_yml(meta)
    assert challenge_schema.parse_challenge_yml(out) == meta
    assert challenge_schema.dump_challenge_yml(meta) == out
    assert b"flag_prefix: APS" in out and b"memory: 256m" in out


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


def test_mana_defaults_to_zero_and_zero_is_valid():
    meta = challenge_schema.ChallengeMeta.model_validate({"slug": "a", "name": "A", "category": "w", "value": 100, "scenario": "single",
                                                          "flag": "f", "services": [{"name": "app", "port": 80, "entry": True}]})
    assert meta.instance.mana == 0
    assert challenge_schema.InstanceSpec(mana=0).mana == 0


def test_shared_defaults_false_and_needs_folder_service():
    assert challenge_schema.ServiceSpec(name="a").shared is False
    with pytest.raises(ValidationError, match="shared"):
        challenge_schema.ServiceSpec(name="a", image="mariadb:11", shared=True)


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
