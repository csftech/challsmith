"""The authoring web app against the real stack: everything goes through the BFF on :3000."""
import io
import re
import secrets
import time
import zipfile

import requests
from conftest import (CTFD, INSTANCE_TIMEOUT, WEB, check, ctfd_challenge, get_until, instance_url, put_file, publish,
                      start_instance, submit, wait_batch, web_login)

DOCKERFILE = "services/app/Dockerfile"


def flag_of(url):
    return re.search(r"CTF\{[^}]*\}", get_until(url + "/", "CTF{")).group(0)


def published(web, admin, slug):
    status, log = publish(web, slug)
    assert status == "succeeded", log
    return ctfd_challenge(admin, slug)


def test_single_template_publish(web, admin, new_challenge, register_user):
    slug = new_challenge("php")
    put_file(web, slug, "services/app/index.php", "<?php readfile('/flag.txt');")
    cid = published(web, admin, slug)["id"]
    alice, bob = register_user("alice"), register_user("bob")
    flag_a, flag_b = flag_of(start_instance(alice, cid)), flag_of(start_instance(bob, cid))
    assert flag_a != flag_b
    assert submit(alice, cid, flag_a) == "correct"
    assert submit(bob, cid, flag_a) == "incorrect"


def test_multi_template_publish(web, admin, new_challenge, register_user):
    slug = new_challenge("nginx-php-db")
    # an image-only service exercises the mirror: official image pulled, pushed to the local registry
    meta = check(web.get(f"{WEB}/api/challenges/{slug}"))["meta"]
    meta["services"].append({"name": "cache", "image": "nginx:1.30-alpine", "port": None, "entry": False, "env": {}, "shared": False})
    check(web.put(f"{WEB}/api/challenges/{slug}", json=meta))
    db_page = (
        "<?php\n"
        "$p = new PDO('mysql:host=db;dbname=app', 'root', getenv('DB_PASSWORD'));\n"
        "echo 'notes=' . $p->query('SELECT COUNT(*) FROM notes')->fetchColumn();\n"
    )
    put_file(web, slug, "shared/app/db.php", db_page)
    cid = published(web, admin, slug)["id"]
    tags = requests.get("http://127.0.0.1:5000/v2/challsmith/mirror/nginx/tags/list", timeout=30).json()["tags"]
    assert "1.30-alpine" in tags
    # the template's own files must be readable by php-fpm (build-context modes), before we replace any
    dave = register_user("dave")
    dave_url = start_instance(dave, cid)
    wait_seconds = check(web.get(f"{WEB}/api/settings/instance-start"))["wait_seconds"]
    assert wait_seconds > 0, "the Settings page wait must be above 0 for this check"
    # the link only appears once db is healthy, so the init SQL has run: one request, no retry
    page = requests.get(dave_url + "/db.php", timeout=30)
    assert page.status_code == 200 and page.text.startswith("notes="), f"db.php -> {page.status_code} {page.text[:80]!r}"
    get_until(dave_url + "/", "Replace this page")
    put_file(web, slug, "shared/app/index.php", "<?php echo getenv('FLAG');")
    put_file(web, slug, "shared/app/s.css", "body{}")
    assert published(web, admin, slug)["id"] == cid
    user = register_user("carol")
    url = start_instance(user, cid)
    assert submit(user, cid, flag_of(url)) == "correct"
    get_until(url + "/s.css", "body{}")
    # dave's running instance sees the new content too. php's new image names a new volume, so the update
    # re-creates web on a new port: re-read dave's address on every try (none while the update runs)
    deadline, seen = time.time() + INSTANCE_TIMEOUT, []
    while True:
        now = instance_url(dave, cid, seen.append)
        if now:
            try:
                r = requests.get(now + "/s.css", timeout=40)
                if "body{}" in r.text:
                    break
                seen.append(f"{now}/s.css -> {r.status_code}")
            except requests.RequestException as e:
                seen.append(f"{now}/s.css -> {e}")
        assert time.time() < deadline, f"dave's instance never served the new s.css, last saw {seen[-1]}"
        time.sleep(3)
    css = requests.get(url + "/s.css", timeout=30)
    assert css.status_code == 200 and "text/css" in css.headers["Content-Type"]


def test_mongo_template_publish(web, admin, new_challenge, register_user):
    slug = new_challenge("nginx-php-mongo")
    cid = published(web, admin, slug)["id"]
    user = register_user("erin")
    url = start_instance(user, cid)
    wait_seconds = check(web.get(f"{WEB}/api/settings/instance-start"))["wait_seconds"]
    assert wait_seconds > 0, "the Settings page wait must be above 0 for this check"
    # the link only appears once db is healthy, so the init script has run: one request, no retry
    page = requests.get(url + "/", timeout=30)
    assert page.status_code == 200 and "Replace this note with your challenge data." in page.text, \
        f"/ -> {page.status_code} {page.text[:80]!r}"
    composer = requests.get(url + "/composer.json", timeout=30)
    assert composer.status_code == 404, f"/composer.json -> {composer.status_code}"


def test_republish_updates_same_challenge(web, admin, new_challenge):
    slug = new_challenge("php")
    first = published(web, admin, slug)
    meta = check(web.get(f"{WEB}/api/challenges/{slug}"))["meta"]
    new_value = first["value"] + 37
    check(web.put(f"{WEB}/api/challenges/{slug}", json={**meta, "value": new_value}))
    assert check(web.get(f"{WEB}/api/challenges/{slug}"))["status"]["publish"] == "modified"
    second = published(web, admin, slug)
    assert second["id"] == first["id"]  # PATCH, not a new challenge
    assert second["value"] == new_value
    assert check(web.get(f"{WEB}/api/challenges/{slug}"))["status"]["publish"] == "published"


def test_rename_then_republish(web, admin, new_challenge):
    old = new_challenge("php")
    first = published(web, admin, old)  # the CTFd name is the old slug it was created with
    new = old + "-r"
    meta = check(web.get(f"{WEB}/api/challenges/{old}"))["meta"]
    try:
        check(web.put(f"{WEB}/api/challenges/{old}", json={**meta, "slug": new}))
        assert web.get(f"{WEB}/api/challenges/{old}").status_code == 404
        assert check(web.get(f"{WEB}/api/challenges/{new}"))["status"]["publish"] == "modified"
        status, log = publish(web, new)
        assert status == "succeeded", log
        second = ctfd_challenge(admin, old)  # the name did not change, so look it up by old
        assert second["id"] == first["id"]
        assert f"/{new}-app:" in second["additional"]["image"]
    finally:
        assert web.delete(f"{WEB}/api/challenges/{new}", timeout=INSTANCE_TIMEOUT).ok


def test_publish_failure_keeps_ctfd(web, admin, new_challenge):
    slug = new_challenge("php")
    before = published(web, admin, slug)
    assert before["additional"]
    put_file(web, slug, DOCKERFILE, "FROM scratch\nRUN false\n")
    status, log = publish(web, slug)
    assert status == "failed"
    assert "docker" in log.lower() and "false" in log, log
    after = ctfd_challenge(admin, slug)
    assert after["id"] == before["id"] and after["additional"] == before["additional"]


def start_batch(web, slugs):
    return check(web.post(f"{WEB}/api/publish-batches", json={"slugs": slugs}))["batch_id"]


def test_bulk_publish_order_and_results(web, admin, new_challenge):
    same, broken, fresh = new_challenge("php"), new_challenge("php"), new_challenge("php")
    published(web, admin, same)  # published and unchanged: skipped
    put_file(web, broken, DOCKERFILE, "FROM scratch\nRUN false\n")
    batch = wait_batch(web, start_batch(web, [broken, same, fresh]))
    assert batch["status"] == "finished"
    assert [(i["slug"], i["status"], i["note"]) for i in batch["items"]] == [
        (broken, "failed", None), (same, "skipped", "up_to_date"), (fresh, "succeeded", None)]
    runs = [i["run_id"] for i in batch["items"]]
    assert runs[1] is None and runs[0] < runs[2]  # one at a time, in the order sent
    assert "false" in check(web.get(f"{WEB}/api/publish-runs/{runs[0]}"))["log"]
    assert ctfd_challenge(admin, fresh)["id"]
    listed = check(web.get(f"{WEB}/api/challenges"))["items"]
    publish_status = {i["slug"]: i["publish"] for i in listed}
    assert (publish_status[broken], publish_status[same], publish_status[fresh]) == ("draft", "published", "published")


def test_bulk_publish_cancel(web, new_challenge):
    slow, second, third = new_challenge("php"), new_challenge("php"), new_challenge("php")
    r = web.get(f"{WEB}/api/challenges/{slow}/files/{DOCKERFILE}")
    assert r.ok, r.text[:200]
    put_file(web, slow, DOCKERFILE, r.text.rstrip("\n") + "\nRUN sleep 15\n")  # time to cancel while it builds
    batch_id = start_batch(web, [slow, second, third])
    wait_batch(web, batch_id, lambda batch: batch["items"][0]["status"] == "running")
    assert check(web.post(f"{WEB}/api/publish-batches/{batch_id}/cancel")) == {"ok": True}
    batch = wait_batch(web, batch_id)
    assert batch["status"] == "cancelled" and batch["cancel_requested"] is True
    assert [i["status"] for i in batch["items"]] == ["succeeded", "cancelled", "cancelled"]


def test_requires_login():
    assert requests.get(WEB + "/api/challenges").status_code == 401
    s = web_login()
    r = s.post(WEB + "/api/challenges", json={"slug": "x", "template": "php", "name": "x"},
               headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_backup_roundtrip(web, new_challenge):
    new_challenge("php")
    r = web.get(f"{WEB}/api/backup")
    assert r.ok and r.content
    items = check(web.post(f"{WEB}/api/sync/archive/preview", files={"file": ("b.tar.gz", r.content)}))["items"]
    assert items and all(i["status"] == "unchanged" for i in items), items


def _categorised(web, new_challenge, category):
    slug = new_challenge("php")
    meta = check(web.get(f"{WEB}/api/challenges/{slug}"))["meta"]
    check(web.put(f"{WEB}/api/challenges/{slug}", json={**meta, "category": category}))
    return slug


def _order(web):
    return [i["slug"] for i in check(web.get(f"{WEB}/api/challenges"))["items"]]


def _public_names(user):
    return [c["name"] for c in check(user.get(CTFD + "/api/v1/challenges"))["data"]]


def _save_order(web, order):
    assert check(web.put(f"{WEB}/api/challenges/order", json={"order": order})) == {"ok": True}


def test_reorder_syncs_to_ctfd(web, admin, new_challenge, register_user):
    cat_a, cat_b = f"e2e-a-{secrets.token_hex(3)}", f"e2e-b-{secrets.token_hex(3)}"
    one, two = _categorised(web, new_challenge, cat_a), _categorised(web, new_challenge, cat_a)
    for slug in (one, two):
        published(web, admin, slug)
    user = register_user("order")
    order = _order(web)
    assert order.index(one) < order.index(two)

    swapped = list(order)
    i, j = swapped.index(one), swapped.index(two)
    swapped[i], swapped[j] = two, one
    _save_order(web, swapped)
    assert _order(web) == swapped
    for slug in (one, two):  # CTFd's admin view agrees with the web app's order
        assert ctfd_challenge(admin, slug)["position"] == swapped.index(slug) + 1
    names = _public_names(user)
    assert names.index(two) < names.index(one)

    third = _categorised(web, new_challenge, cat_b)
    published(web, admin, third)
    order = _order(web)
    assert order[-1] == third  # a new challenge goes last
    front = [s for s in order if s == third] + [s for s in order if s != third]
    _save_order(web, front)
    assert _public_names(user)[0] == third


def test_file_operations(web, new_challenge):
    slug = new_challenge("php")
    base = f"{WEB}/api/challenges/{slug}"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("site/a.php", "<?php echo 1;")
        z.writestr("site/css/s.css", "body{}")
    r = web.post(f"{base}/upload", params={"dir": "services/app"}, files={"file": ("site.zip", buf.getvalue())})
    assert r.ok, r.text

    def move(items, mode, overwrite=False):
        return web.post(f"{base}/files-move", json={"items": items, "mode": mode, "overwrite": overwrite})

    r = move([{"src": "services/app/site", "dst": "shared/site"}], "move")
    assert r.status_code == 200, r.text
    r = web.get(f"{base}/files/shared/site/css/s.css")
    assert r.ok and r.text == "body{}"
    assert web.get(f"{base}/files/services/app/site/a.php").status_code == 404

    copy = [{"src": "shared/site/a.php", "dst": "shared/b.php"}]
    assert move(copy, "copy").status_code == 200
    r = move(copy, "copy")
    assert r.status_code == 409 and r.json()["code"] == "file_conflict", r.text
    assert move(copy, "copy", overwrite=True).status_code == 200

    r = web.post(f"{base}/files-archive", json={"paths": ["shared/site"]})
    assert r.ok, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "site/a.php" in names and "site/css/s.css" in names

    r = web.post(f"{base}/files-delete", json={"paths": ["shared/site", "shared/b.php"]})
    assert r.ok, r.text
    assert web.get(f"{base}/files/shared/site/a.php").status_code == 404
    assert web.get(f"{base}/files/shared/b.php").status_code == 404
