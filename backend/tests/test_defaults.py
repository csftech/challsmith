import pytest
from sqlalchemy import select
from pydantic import ValidationError

from app.models import Challenge
from app.schemas.challenge_schema import ChallengeMeta
from test_auth import admin_env  # noqa: F401  (fixture reused)
from test_challenges import api, make  # noqa: F401  (fixtures reused)

URL = "/settings/challenge-defaults"


def prefix_of(api, slug):
    return api.get(f"/challenges/{slug}").json()["meta"]["flag_prefix"]


def test_defaults_start_with_ctf(api):
    assert api.get(URL).json() == {"flag_prefix": "CTF"}


def test_put_defaults_and_new_challenge_uses_it(api):
    r = api.put(URL, json={"flag_prefix": "LAB"})
    assert r.status_code == 200
    assert r.json()["flag_prefix"] == "LAB"
    assert make(api, "c1", "php").status_code == 200
    assert prefix_of(api, "c1") == "LAB"


def test_put_defaults_strips_the_value(api):
    assert api.put(URL, json={"flag_prefix": " LAB "}).json() == {"flag_prefix": "LAB"}
    assert api.get(URL).json() == {"flag_prefix": "LAB"}


def test_existing_challenge_keeps_its_prefix(api):
    make(api, "c1")
    assert prefix_of(api, "c1") == "CTF"
    api.put(URL, json={"flag_prefix": "LAB"})
    assert prefix_of(api, "c1") == "CTF"


@pytest.mark.parametrize("bad", ["", "A B", "CTF{", "中文", "x" * 33])
def test_put_defaults_rejects(api, bad):
    r = api.put(URL, json={"flag_prefix": bad})
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_flag_prefix"
    assert api.get(URL).json() == {"flag_prefix": "CTF"}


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
    assert prefix_of(api, "c1") == "LAB"


def test_editor_put_rejects_bad_prefix(api):
    make(api, "c1")
    meta = api.get("/challenges/c1").json()["meta"]
    r = api.put("/challenges/c1", json={**meta, "flag_prefix": "A B"})
    assert r.status_code == 422
    assert "flag_prefix" in r.text
