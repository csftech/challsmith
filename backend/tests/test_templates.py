import pytest

from app.services import template_service
from app.schemas import challenge_schema
from test_auth import admin_env, bearer, login  # noqa: F401  (fixture reused)

NAMES = {"php", "python-flask", "node-nextjs", "nginx-php-db", "tcp"}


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
