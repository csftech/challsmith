import json

import pytest

from app.services import template_service
from app.schemas import challenge_schema
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)

NAMES = {"php", "python-flask", "node-nextjs", "nginx-php-db", "nginx-php-mongo", "tcp"}


def test_lists_all_templates():
    infos = template_service.list_templates()
    assert {t.name for t in infos} == NAMES
    assert all(t.description and t.scenario in ("single", "multi") for t in infos)


@pytest.mark.parametrize("name", sorted(NAMES))
def test_instantiate_roundtrip(name):
    meta, files = template_service.instantiate(name, "my-chall", "My Chall", "CTF", 25, "Misc")
    assert (meta.slug, meta.name, meta.template) == ("my-chall", "My Chall", name)
    assert (meta.flag, meta.tags, meta.description) == ("my_chall", [], "")
    # the settings decide points and category for every template, tcp's old Pwn included
    assert (meta.value, meta.category) == (25, "Misc")
    assert "template.yml" not in files
    for s in meta.services:
        if not s.image:
            assert f"services/{s.name}/Dockerfile" in files
    assert challenge_schema.from_folder(challenge_schema.to_folder(meta, files)) == (meta, files)


def test_nginx_php_db_shares_site_and_sql():
    meta, files = template_service.instantiate("nginx-php-db", "x", "X", "CTF", 10, "Lab")
    assert {"shared/app/index.php", "shared/db/init.sql", "services/db/Dockerfile"} <= set(files)
    assert "services/php/index.php" not in files
    by = {s.name: s for s in meta.services}
    assert by["web"].mount == "php:/app" and by["web"].shared is False
    assert by["php"].shared is True and by["db"].shared is True
    assert b"shared/" not in files["services/web/Dockerfile"]


def test_nginx_php_mongo_layout():
    meta, files = template_service.instantiate("nginx-php-mongo", "x", "X", "CTF", 10, "Lab")
    assert {"shared/app/index.php", "shared/app/composer.json", "shared/db/init.js", "services/php/Dockerfile",
            "services/db/Dockerfile", "services/db/healthcheck.sh", "services/web/default.conf"} <= set(files)
    by = {s.name: s for s in meta.services}
    assert by["web"].mount == "php:/app" and by["web"].shared is False
    assert by["php"].shared is True and by["php"].env == {"DB_PASSWORD": "change-me"}
    assert by["db"].shared is True and by["db"].env == {
        "MONGO_INITDB_ROOT_USERNAME": "root", "MONGO_INITDB_ROOT_PASSWORD": "change-me", "MONGO_INITDB_DATABASE": "app"}


def test_nginx_php_mongo_composer_uses_github_only():
    _, files = template_service.instantiate("nginx-php-mongo", "x", "X", "CTF", 10, "Lab")
    composer = json.loads(files["shared/app/composer.json"])
    first, *rest = composer["repositories"]
    assert first == {"packagist.org": False}
    assert {r["url"] for r in rest} == {
        "https://github.com/mongodb/mongo-php-library.git", "https://github.com/php-fig/log.git",
        "https://github.com/symfony/polyfill-php84.git", "https://github.com/symfony/polyfill-php85.git"}
    assert all(r["type"] == "vcs" and r["no-api"] is True for r in rest)
    assert composer["require"] == {"mongodb/mongodb": "^2.5"}


def test_nginx_php_mongo_php_build_guards_tls():
    _, files = template_service.instantiate("nginx-php-mongo", "x", "X", "CTF", 10, "Lab")
    dockerfile = files["services/php/Dockerfile"].decode()
    for sid, env in (("https_proxy", "https_proxy"), ("no_proxy", "no_proxy"), ("git_ssl_no_verify", "GIT_SSL_NO_VERIFY")):
        assert f"--mount=type=secret,id={sid},env={env},required=false" in dockerfile
    guard = '[ "${GIT_SSL_NO_VERIFY:-}" = true ] || unset GIT_SSL_NO_VERIFY'
    assert guard in dockerfile and dockerfile.index(guard) < dockerfile.index("composer install")
    assert "FROM composer:2 AS composer" in dockerfile
    assert dockerfile.count("FROM csftech/php-ext:8.6-fpm-alpine") == 2


def test_nginx_php_mongo_hides_composer_files():
    _, files = template_service.instantiate("nginx-php-mongo", "x", "X", "CTF", 10, "Lab")
    conf = files["services/web/default.conf"].decode()
    assert "location ^~ /vendor/" in conf and r"location ~ ^/composer\.(json|lock)$" in conf


def test_unknown_template():
    with pytest.raises(KeyError):
        template_service.instantiate("nope", "x", "X", "CTF", 10, "Lab")


def test_route(client, db):
    token = login(client).json()["token"]
    r = client.get("/templates", headers=bearer(token))
    assert r.status_code == 200
    assert {t["name"] for t in r.json()} == NAMES


@pytest.mark.parametrize("name", ["..", "php/../php", ".", "", "/etc"])
def test_instantiate_rejects_path_tricks(name):
    with pytest.raises(KeyError):
        template_service.instantiate(name, "x", "X", "CTF", 10, "Lab")
