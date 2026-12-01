# 共用資料夾 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每題多一個 `shared/` 資料夾，自行建置的服務可勾選使用；`nginx-php-db` 範本改成網站放 `shared/app/`、初始化 SQL 放 `shared/db/`，三個服務共用。

**Architecture:** `ServiceSpec.shared` 存在 `challenge.yml`；路徑驗證放行 `shared/`；發布時把 `shared/` 複製進勾選服務的建置內容，image tag 的 hash 一併計入；範本的頂層 `shared/` 對應到題目的 `shared/`；編輯頁加勾選框與上傳目的地。

**Tech Stack:** FastAPI、Pydantic v2、SQLAlchemy、Next.js 16、next-intl、node --test、nginx 1.30、MariaDB 11。

**Spec:** `docs/superpowers/specs/2026-12-01-shared-folder-design.md`

## Global Constraints

- 題目檔案的頂層資料夾只有 `services/` 與 `shared/`；建置內容裡共用資料夾的名稱固定為 `shared/`。
- `ServiceSpec.shared: bool = False`；有 `image` 又 `shared: true` 時驗證失敗。
- `shared` 為 `false` 時不寫進 `challenge.yml`，也不進 `content_hash`：沒有勾選任何服務的題目，`challenge.yml` 與 `content_hash` 必須和改動前位元組相同。
- 沒勾選的服務，`service_hash` 與 image tag 和改動前相同。
- 建置內容檔案 `0644`、目錄 `0755`（沿用 `_write_context`）。
- `nginx-php-db`：網站 `shared/app/`，SQL `shared/db/`，web 與 php `COPY shared/app/ /app/`，db `FROM mariadb:11` 並 `COPY shared/db/ /docker-entrypoint-initdb.d/`，三個服務 `shared: true`；`init.sql` 建立資料表 `notes`。
- 分層：routes → services → repositories／clients；模組以帶後綴的名稱匯入，不用 `as`。
- 前端文字一律走 next-intl，`en.json` 與 `zh-TW.json` 的鍵必須一致。
- 測試只用假帳密。commit 結尾加上實作者自己模型的 `Co-Authored-By`，LF，不 push。
- 後端測試 `sh backend/tests/run.sh`、前端 `docker build frontend`、範本 `sh tests/templates-smoke.sh`，都在 dev VM 上以 aps 執行（臨時容器，不碰 challsmith stack）。

## Review Focus

- 升級後的既有題目：狀態維持「已發布」，Git 匯出的 `challenge.yml` 不變（Task 1 的固定 hash 與 dump 測試）。
- 在編輯頁把已勾選共用的服務改成現成 image：存檔前自動取消勾選，不會收到 422（Task 4 的 `toMeta`，Task 5 用 Playwright 確認）。
- 經由 `shared` 的路徑技巧：`shared/../challenge.yml`、只有 `shared`、上傳到 `dir=shared/..`，全部回 400 且不改任何檔案（Task 1）。
- 共用資料夾有檔案但沒有服務勾選：發布時不放進任何建置內容，tag 不變（Task 2）。
- 含共用資料夾的題目經過備份還原：預覽為 unchanged，`shared/` 與 `shared: true` 都在（Task 3）。

---

### Task 1: 資料欄位、hash 與路徑

**Files:**
- Modify: `backend/app/schemas/challenge_schema.py`（`ServiceSpec`、`dump_challenge_yml`）
- Modify: `backend/app/utils/hash_util.py`（`content_hash`、`service_hash`）
- Modify: `backend/app/services/challenge_service.py`（`service_path`）
- Test: `backend/tests/test_challenge_format.py`、`backend/tests/test_hashing.py`、`backend/tests/test_challenges.py`

**Interfaces:**
- Produces: `ServiceSpec.shared: bool`；`hash_util.service_hash(files: dict[str, bytes], service: str, shared: bool = False) -> str`；`service_path` 接受 `shared/...`（`need_rest=True` 時至少 `shared/<x>`，`need_rest=False` 時 `shared` 本身也可）。

- [ ] **Step 1: 在未修改的程式上算出固定值**

在 VM 的測試 image 裡算 `hash_util.content_hash(META, {"services/app/index.php": b"<?php"})`（`META` 取自 `test_hashing.py`），記下十六進位字串，下一步寫進測試。

- [ ] **Step 2: 寫測試**

```python
# test_hashing.py
def test_content_hash_unchanged_for_existing_challenges():
    assert hash_util.content_hash(META, {"services/app/index.php": b"<?php"}) == "<Step 1 的值>"

def test_content_hash_changes_with_shared():
    shared = META.model_copy(update={"services": [META.services[0].model_copy(update={"shared": True})]})
    assert hash_util.content_hash(shared, {}) != hash_util.content_hash(META, {})

def test_service_hash_includes_shared_only_when_opted():
    f = {"services/app/x": b"1", "shared/a": b"1"}
    g = {**f, "shared/a": b"2"}
    assert hash_util.service_hash(f, "app") == hash_util.service_hash(g, "app")
    assert hash_util.service_hash(f, "app", True) != hash_util.service_hash(g, "app", True)
    assert hash_util.service_hash(f, "app") == hash_util.service_hash({"services/app/x": b"1"}, "app")
```

```python
# test_challenge_format.py
def test_shared_defaults_false_and_needs_folder_service():
    assert challenge_schema.ServiceSpec(name="a").shared is False
    with pytest.raises(ValidationError, match="shared"):
        challenge_schema.ServiceSpec(name="a", image="mariadb:11", shared=True)

def test_dump_omits_shared_false():
    # 以 SPEC 解析出的 meta：全部 shared=False 時輸出不含 "shared"；把第一個服務設 True 後輸出含 "shared: true"，且 parse 回來相等
```

```python
# test_challenges.py
# test_put_file_bad_path 的參數加上 "shared", "shared/", "shared%2F..%2Fchallenge.yml", "other/x"
# test_upload_rejections_change_nothing 加上 dir=shared/.. 回 400
def test_shared_folder_files(api):
    # make(api)；PUT shared/css/a.css → 200，GET 讀回相同內容，DELETE → 200 後列表沒有它
    # 上傳 zip 到 dir=shared/app → shared/app/<zip 內路徑>；單一檔案到 dir=shared → shared/<檔名>
    # 有 shared/ 檔案時 PUT meta（例如改 value）→ 200，shared/ 不算孤兒檔案
def test_put_meta_rejects_shared_image_service(api):
    # make(api)；把 app 服務設 image="php:8.6-cli-alpine" 且 shared=True → 422
```

- [ ] **Step 3: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_hashing.py tests/test_challenge_format.py tests/test_challenges.py`
Expected: 新測試 FAIL（固定 hash 那一題此時會 PASS，它防的是之後的回歸）。

- [ ] **Step 4: 實作**

- `ServiceSpec` 加 `shared: bool = False` 與 `model_validator(mode="after")`，`image` 與 `shared` 同時存在時 `ValueError`，訊息含服務名稱與 `shared`。
- `dump_challenge_yml`：`shared` 為 `False` 時刪掉該鍵。
- `content_hash`：`model_dump(mode="json")` 後，每個服務的 `shared` 為 `False` 就刪掉該鍵，其餘不動（`None` 欄位照舊保留，舊 hash 才會相同）。
- `service_hash`：`shared=True` 時把 `shared/` 開頭的檔案一起算。
- `service_path`：第一段是 `shared` 時放行（`need_rest` 規則見 Interfaces），錯誤訊息改成 `path must be inside shared/ or services/<service without image>/`，docstring 同步。

- [ ] **Step 5: 跑測試確認通過**

Run: `sh backend/tests/run.sh`
Expected: 全部 PASS。

- [ ] **Step 6: Commit**

```bash
git add backend/app backend/tests
git commit -m "feat(api): shared folder field, paths and hashes"
```

### Task 2: 發布時帶入共用資料夾

**Files:**
- Modify: `backend/app/services/publish_service.py`（`_write_context`、`run_publish` 的 tag）
- Test: `backend/tests/test_publish.py`

**Interfaces:**
- Consumes: Task 1 的 `ServiceSpec.shared`、`service_hash(files, name, shared)`。
- Produces: `_write_context(dest: Path, files: dict[str, bytes], service: str, shared: bool = False) -> None`；衝突時 `ValueError`，訊息列出所有 `services/<服務>/shared/...` 路徑。

- [ ] **Step 1: 寫測試**

```python
def test_write_context_shared(tmp_path):
    files = {"services/app/Dockerfile": b"y", "shared/a/b.css": b"c", "services/other/z": b"z"}
    # shared=True：路徑集合為 {".", "Dockerfile", "shared", "shared/a", "shared/a/b.css"}，模式同 test_write_context_modes
    # shared=False（另一個目錄）：只有 {".", "Dockerfile"}

def test_write_context_shared_clash(tmp_path):
    files = {"services/app/Dockerfile": b"y", "services/app/shared/x": b"1", "shared/x": b"2"}
    with pytest.raises(ValueError, match="services/app/shared/x"):
        publish_service._write_context(tmp_path / "c", files, "app", True)
    # shared=False 時同一組檔案不報錯，services/app/shared/x 照常放進 shared/x

def test_publish_builds_with_shared_folder(db):
    # php 範本建 c1，update_meta 把 app 設 shared=True，put_files 加 shared/s.css
    # FakeDocker.build 記錄每個 tag 的建置內容檔案清單；發布成功，app 的內容含 "shared/s.css"
    # tag 結尾為 service_hash(files, "app", True)[:12]

def test_publish_ignores_unused_shared_folder(db):
    # php 範本建 c1，只 put shared/s.css（不勾選）；建置內容不含 shared/，tag 結尾為 service_hash(files, "app")[:12]

def test_publish_fails_on_shared_clash(db):
    # app 設 shared=True 並放 services/app/shared/x；run 為 failed，log 含 "services/app/shared/x"，CTFd 沒被呼叫
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_publish.py`
Expected: 新測試 FAIL。

- [ ] **Step 3: 實作**

`_write_context` 在 `shared=True` 時先檢查衝突再寫入 `dest/shared/...`；`run_publish` 呼叫 `_write_context(Path(tmp), files, svc.name, svc.shared)`，tag 用 `service_hash(files, svc.name, svc.shared)`。

- [ ] **Step 4: 跑測試確認通過**

Run: `sh backend/tests/run.sh`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/publish_service.py backend/tests/test_publish.py
git commit -m "feat(api): build services with the shared folder"
```

### Task 3: `nginx-php-db` 範本、範本載入與文件

**Files:**
- Modify: `backend/app/services/template_service.py`（`instantiate`）
- Delete: `backend/templates/nginx-php-db/php/index.php`
- Create: `backend/templates/nginx-php-db/shared/app/index.php`（原 `index.php` 內容）、`backend/templates/nginx-php-db/shared/db/init.sql`、`backend/templates/nginx-php-db/db/Dockerfile`
- Modify: `backend/templates/nginx-php-db/{template.yml,web/Dockerfile,web/default.conf,php/Dockerfile}`
- Modify: `tests/templates-smoke.sh`、`tests/e2e/test_webapp.py`、`README.md`、`README_ZH-TW.md`
- Test: `backend/tests/test_templates.py`、`backend/tests/test_challenges.py`、`backend/tests/test_publish.py`、`backend/tests/test_sync.py`

**Interfaces:**
- Consumes: Task 1、Task 2。
- Produces: 範本目錄頂層 `shared/` → 題目 `shared/`。

- [ ] **Step 1: 寫測試**

```python
# test_templates.py
def test_nginx_php_db_shares_site_and_sql():
    meta, files = template_service.instantiate("nginx-php-db", "x", "X")
    assert {"shared/app/index.php", "shared/db/init.sql", "services/db/Dockerfile"} <= set(files)
    assert "services/php/index.php" not in files
    assert all(s.shared and s.image is None for s in meta.services)
```

```python
# test_sync.py
def test_archive_roundtrip_keeps_shared(api):
    # 用 nginx-php-db 建 m1（直接 api.post，不改 make 的預設）；/backup 的 tar 含 m1/shared/app/index.php
    # 預覽結果 m1 為 unchanged；challenge.yml 解析後三個服務 shared 皆為 True
```

修正因範本改變而失效的既有測試：
- `test_put_file_to_image_service_rejected`：改用 php 範本，先 PUT meta 加一個 `{"name": "db", "image": "mariadb:11"}` 的服務，再對 `services/db/x` PUT → 400。
- `test_put_meta_orphans` 的 m4：改成 image 時一併設 `"shared": False`。
- `test_build_additional_multi`：`images` 加入 db 的自建 tag 並斷言 db 用它；mirror 的斷言改用一份 db 設 `image="mariadb:11"`、`shared=False` 的 meta。
- `test_publish_success`：nginx-php-db 改為 3 次 build、沒有 pull；另加 `test_publish_mirrors_image_service`（php 範本加 `mariadb:11` 服務，斷言 pull `mariadb:11` 並 push `{PREFIX}/mirror/mariadb:11`）。

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_templates.py tests/test_sync.py`
Expected: 新測試 FAIL。

- [ ] **Step 3: 實作範本與載入**

- `instantiate`：相對路徑以 `shared/` 開頭時原樣當作題目路徑，其他照舊加 `services/`。
- `template.yml`：db 拿掉 `image`，三個服務加 `shared: true`，環境變數不變；`description` 改成 `nginx, PHP-FPM and MariaDB, three containers; site in shared/app, init SQL in shared/db`。
- `web/default.conf`：

```nginx
server {
    listen 80;
    root /app;
    index index.php index.html;
    # Resolve php at request time so nginx starts even before the php container exists.
    resolver 127.0.0.11 valid=10s;
    set $app php:9000;

    location / {
        try_files $uri $uri/ =404;
    }

    location ~ \.php$ {
        try_files $uri =404;
        include fastcgi_params;
        fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
        fastcgi_pass $app;
    }
}
```

- `web/Dockerfile` 加 `COPY shared/app/ /app/`；`php/Dockerfile` 的 `COPY index.php /app/index.php` 改成 `COPY shared/app/ /app/`；`db/Dockerfile` 為 `FROM mariadb:11` 加 `COPY shared/db/ /docker-entrypoint-initdb.d/`。
- `init.sql`：註解說明它在資料庫第一次啟動時執行、`FLAG` 也會傳進 db 容器（要把 flag 寫進資料庫可改用同目錄的 `.sh`），內容 `CREATE TABLE notes (id INT AUTO_INCREMENT PRIMARY KEY, body TEXT NOT NULL);`。

- [ ] **Step 4: 修改 smoke 與 e2e**

- `templates-smoke.sh`：`build` 改為先複製到臨時目錄，範本有 `shared/` 時一併複製成 `<ctx>/shared`。nginx-php-db 區塊在臨時的 `shared/app/` 額外放 `smoke.css`（`body{}`）與 `sub/two.php`（`<?php echo "two-" . (1 + 1);`），建三個 image（db 改用自建 image），檢查：`/` 回 200；`/smoke.css` 回 200 且 `Content-Type: text/css`；`/sub/two.php` 內容為 `two-2`；`/nope.php` 與 `/nope` 回 404；`docker exec` 進 db 用 `mariadb -uroot -pchange-me app -e 'SHOW TABLES'` 看得到 `notes`（等待 db 就緒）。臨時目錄在 `cleanup` 一併刪除。
- `test_webapp.py::test_multi_template_publish`：改寫 `shared/app/index.php`；拿掉 mirror 的 mariadb 斷言（db 已改為自建，mirror 由 `test_publish_mirrors_image_service` 涵蓋）；加上寫入 `shared/app/s.css` 後，實例的 `/s.css` 回 200 且 `Content-Type` 含 `text/css`。

- [ ] **Step 5: 更新 README（英文與中文）**

- 撰寫步驟 2：多個服務都需要的檔案放 `shared/`，在需要的服務勾選「共用資料夾」，建置時會拿到整份 `shared/`（例如 `COPY shared/app/ /app/`），只有自行建置的服務能勾選；可以上傳到服務資料夾或共用資料夾。
- 範本表格 `nginx-php-db`：網站放 `shared/app/`，資料庫第一次啟動時執行的 SQL 放 `shared/db/`，兩個子資料夾都至少要留一個檔案，否則建置失敗。

- [ ] **Step 6: 跑測試確認通過**

Run: `sh backend/tests/run.sh` 與 `sh tests/templates-smoke.sh`
Expected: 全部 PASS，smoke 最後一行 `ALL PASS`。e2e 需要安裝好的 stack，在 Task 5 執行。

- [ ] **Step 7: Commit**

```bash
git add backend tests README.md README_ZH-TW.md
git commit -m "feat(templates): nginx-php-db shares the site and init SQL"
```

### Task 4: 編輯頁的勾選框與上傳目的地

**Files:**
- Modify: `frontend/lib/api.ts`（`Service` 加 `shared: boolean`）
- Modify: `frontend/app/c/[slug]/page.tsx`
- Modify: `frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes: API 回傳的 `meta.services[].shared`；`PUT /challenges/{slug}` 接受 `shared`；上傳 `dir=shared` 或 `dir=shared/<子資料夾>`。

- [ ] **Step 1: 實作**

- `SvcForm` 加 `shared: boolean`；`toForm` 帶入；`toMeta` 送 `shared: !s.useImage && s.shared`；新增服務預設 `false`。
- 每列在「現成 image」後加勾選框 `t("useShared")`，`checked={!s.useImage && s.shared}`，`disabled={s.useImage}`；勾選「現成 image」時同時把 `shared` 設為 `false`。
- 上傳狀態改存目錄前綴（`uploadDir`，值為 `services/<名稱>` 或 `shared`）。選單依序列出各服務資料夾 `services/<名稱>`，最後一項 `shared` 顯示 `t("sharedOption")`；預設為第一個服務資料夾，沒有時為 `shared`。拿掉 `noUploadDir` 的判斷與兩個語系的鍵。
- 新鍵：`editor.useShared` = `Shared folder`／`共用資料夾`；`editor.sharedOption` = `shared/ (shared folder)`／`shared/（共用資料夾）`。

- [ ] **Step 2: 驗證**

Run: `docker build frontend`（含 typecheck、node 測試與 next build）
Expected: 成功，`messages.test.ts` 兩個語系的鍵一致。

- [ ] **Step 3: Commit**

```bash
git add frontend
git commit -m "feat(web): shared folder checkbox and upload target"
```

### Task 5: VM 驗收（由 controller 執行）

- [ ] 原地升級安裝（`sudo ./install.sh`）：rc 0，沒有重新產生密碼；既有題目的狀態和升級前相同。
- [ ] e2e 全數通過。
- [ ] Playwright：以 `nginx-php-db` 建題目，三個服務都已勾選；把含 `index.php`、`sub/two.php`、`css/site.css` 的 zip 上傳到 `shared/（共用資料夾）`、子資料夾 `app`；發布成功並開啟實例，首頁、`/sub/two.php` 與 `/css/site.css`（`text/css`）都正常；把 php 改成現成 image 時勾選框自動取消且停用，存檔不會 422；zh-TW 與 en 的文字正確。
