import pytest
from sqlalchemy import select
from pydantic import ValidationError

from app.models import Challenge
from app.repositories import setting_repository
from app.schemas.challenge_schema import ChallengeMeta
from app.services import defaults_service
from test_auth import admin_env  # noqa: F401  (fixture reused)
from test_challenges import api, make  # noqa: F401  (fixtures reused)

URL = "/settings/challenge-defaults"
START = {"flag_prefix": "CTF", "value": 10, "category": "Lab"}
FULL = {"flag_prefix": "LAB", "value": 25, "category": "Web"}


def meta_of(api, slug):
    return api.get(f"/challenges/{slug}").json()["meta"]


def test_defaults_start_with_ctf_10_and_lab(api):
    assert api.get(URL).json() == START


def test_put_defaults_and_new_challenge_uses_them(api):
    r = api.put(URL, json=FULL)
    assert r.status_code == 200
    assert r.json() == FULL
    assert make(api, "c1", "php").status_code == 200
    meta = meta_of(api, "c1")
    assert (meta["flag_prefix"], meta["value"], meta["category"]) == ("LAB", 25, "Web")


def test_put_defaults_strips_the_text(api):
    assert api.put(URL, json={**FULL, "flag_prefix": " LAB ", "category": "  Web  "}).json() == FULL
    assert api.get(URL).json() == FULL


def test_existing_challenge_keeps_its_values(api):
    make(api, "c1")
    api.put(URL, json=FULL)
    meta = meta_of(api, "c1")
    assert (meta["flag_prefix"], meta["value"], meta["category"]) == ("CTF", 10, "Lab")


@pytest.mark.parametrize("bad", ["", "A B", "CTF{", "中文", "x" * 33])
def test_put_defaults_rejects(api, bad):
    r = api.put(URL, json={**FULL, "flag_prefix": bad})
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_flag_prefix"
    assert api.get(URL).json() == START


@pytest.mark.parametrize("bad", [0, -1])
def test_put_defaults_rejects_value(api, bad):
    r = api.put(URL, json={**FULL, "value": bad})
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_value"
    assert api.get(URL).json() == START


@pytest.mark.parametrize("bad", [1.5, "10", True, None])
def test_put_defaults_rejects_non_integer_value(api, bad):
    assert api.put(URL, json={**FULL, "value": bad}).status_code == 422
    assert api.get(URL).json() == START


@pytest.mark.parametrize("bad", ["", "   ", "x" * 81, "中" * 81])
def test_put_defaults_rejects_category(api, bad):
    r = api.put(URL, json={**FULL, "category": bad})
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_category"
    assert api.get(URL).json() == START


def test_put_defaults_accepts_80_characters(api):
    assert api.put(URL, json={**FULL, "category": "中" * 80}).status_code == 200
    assert api.get(URL).json()["category"] == "中" * 80


def test_put_defaults_needs_every_field(api):
    assert api.put(URL, json={"flag_prefix": "LAB"}).status_code == 422
    assert api.get(URL).json() == START


def test_stored_defaults_from_an_older_version(api, db):
    setting_repository.put(db, defaults_service.KEY, {"flag_prefix": "OLD"})
    db.commit()
    assert api.get(URL).json() == {"flag_prefix": "OLD", "value": 10, "category": "Lab"}


def test_tcp_challenge_gets_the_default_category(api):
    assert make(api, "t1", "tcp").status_code == 200
    assert meta_of(api, "t1")["category"] == "Lab"


def test_meta_rejects_bad_prefix():
    base = {"slug": "c1", "name": "C", "category": "Web", "scenario": "single",
            "template": "php", "value": 100, "flag": "f", "services": [{"name": "app", "port": 80, "entry": True}]}
    with pytest.raises(ValidationError, match="flag_prefix"):
        ChallengeMeta.model_validate({**base, "flag_prefix": "A B"})
    for good in ("APS", "my_lab-2"):
        assert ChallengeMeta.model_validate({**base, "flag_prefix": good}).flag_prefix == good


def test_requires_session(client, db):
    assert client.get(URL).status_code == 401


def test_stored_challenge_with_bad_prefix_still_loads_and_can_be_repaired(api, db):
    make(api, "c1")
    ch = db.scalar(select(Challenge))
    ch.meta = {**ch.meta, "flag_prefix": ""}  # saved before the rule existed
    db.commit()

    assert [row["slug"] for row in api.get("/challenges").json()["items"]] == ["c1"]
    detail = api.get("/challenges/c1")
    assert detail.status_code == 200
    meta = detail.json()["meta"]
    assert api.put("/challenges/c1", json={**meta, "flag_prefix": "LAB"}).status_code == 200
    assert meta_of(api, "c1")["flag_prefix"] == "LAB"


def test_editor_put_rejects_bad_prefix(api):
    make(api, "c1")
    meta = api.get("/challenges/c1").json()["meta"]
    r = api.put("/challenges/c1", json={**meta, "flag_prefix": "A B"})
    assert r.status_code == 422
    assert "flag_prefix" in r.text
