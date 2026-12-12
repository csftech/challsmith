# nginx-php-mongo 範本與 composer 支援 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增 `nginx-php-mongo` 範本（nginx、PHP-FPM、MongoDB），composer 停用 Packagist、只用 git clone 從 GitHub 取得套件。發佈時把公司代理伺服器以 BuildKit secret 交給題目 build，範本只在 composer 那一步使用。

**Architecture:** 新的 `proxy_secret_util` 產生三個 secret（`https_proxy`、`no_proxy`、`git_ssl_no_verify`），寫檔共用 `nexus_util` 的寫法。`publish_service` 把這三個 secret 加進每個服務的 build，並遮蔽代理伺服器網址裡的密碼。範本照 `nginx-php-db` 的結構：php 的 Dockerfile 先在 vendor stage 安裝套件，再複製進執行用的 image，db 則用 `mongo:8`，以容器 IP 做健康檢查。

**Tech Stack:** Python 3／FastAPI、Docker BuildKit、PHP 8.6（`csftech/php-ext`）、Composer 2、MongoDB 8、nginx、pytest、POSIX sh。

**Spec:** `docs/superpowers/specs/2026-12-12-nginx-php-mongo-design.md`

## Global Constraints

- 範本名稱 `nginx-php-mongo`。映像：web 用 `nginx:1.30-alpine`（同 `nginx-php-db`），php 的兩個 stage 都用 `csftech/php-ext:8.6-fpm-alpine`，composer 執行檔來自具名 stage `FROM composer:2 AS composer`，db 用 `mongo:8`。
- MongoDB 預設要帳密：db 服務 env `MONGO_INITDB_ROOT_USERNAME: root`、`MONGO_INITDB_ROOT_PASSWORD: change-me`、`MONGO_INITDB_DATABASE: app`，php 服務 env `DB_PASSWORD: change-me`，連線時 `authSource` 為 `admin`。
- composer：`composer.json` 第一個 repository 是 `{"packagist.org": false}`，其餘都是 `"type": "vcs"`、`https://github.com/` 開頭、`"no-api": true`。安裝參數 `composer install --no-dev --no-interaction --no-progress --prefer-source --optimize-autoloader`，裝完刪掉 `vendor/` 底下的 `.git`。`composer.json` 必須存在。
- 代理伺服器 secret：id 固定為 `https_proxy`、`no_proxy`、`git_ssl_no_verify`。沒有設定時是空檔案。`git_ssl_no_verify` 只有在 `GIT_SSL_NO_VERIFY` 去掉空白後剛好是 `true` 時才是 `true`，否則為空，與 `infra/ctfd/Dockerfile` 的判斷一致。範本的 composer 步驟開頭一定要有 `[ "${GIT_SSL_NO_VERIFY:-}" = true ] || unset GIT_SSL_NO_VERIFY`。
- 只有發佈題目的 build 拿得到這三個 secret。情境程式的 build（`scenario_service`）與安裝程式不加，執行中的題目容器照舊完全拿不到代理伺服器。
- 發佈記錄要遮蔽 `UPSTREAM_HTTP_PROXY` 與 `UPSTREAM_HTTPS_PROXY` 網址裡的密碼（原樣、解碼後、重新編碼後與 Basic auth 四種寫法）。使用者名稱不遮，理由同 Nexus：太短的名稱會把路徑弄亂。
- nginx 對 `/vendor/` 底下的一切（含 `.php`）與 `/composer.json`、`/composer.lock` 回 404。
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式，註解只寫程式看不出的原因。分層為 routes → services → repositories，模組以帶後綴的名稱匯入，不用 `as`。`nexus_util` 必須維持只用標準函式庫（測試與安裝程式把它當成指令直接執行）。
- 文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`，zh-TW 用台灣用語。
- 測試只用假資料，公開 repo 不能出現 VM 的真實 IP 或帳密。commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`（`<scratchpad>` 由 controller 提供完整路徑），只有 controller 執行 `install.sh`、e2e 與代理伺服器驗收。

## Review Focus

- `challsmith.env` 的 `GIT_SSL_NO_VERIFY` 是空字串、`false`、`1` 或 `TRUE`：不能因此關掉 TLS 檢查（Task 1 的 `test_git_ssl_no_verify_only_for_exact_true`、Task 2 的 Dockerfile 檢查、Task 5 的「不帶 `true` 時 build 失敗」）。
- 代理伺服器網址帶有含 `@`、`%`、`:` 的密碼：發佈記錄裡任何一種寫法都不能出現（Task 1 的 `test_proxy_login_is_masked`）。
- 沒有設定代理伺服器（dev VM、家裡）：空的 secret 不能讓 git 或 composer 出錯，要直接連線（Task 3 的 templates-smoke 以空 secret 建置）。
- 玩家請求 `/vendor/autoload.php`、`/vendor/composer/installed.json`、`/composer.json`：都是 404，`vendor/` 裡的 `.php` 不會被執行（Task 3 的 templates-smoke）。
- MongoDB 啟用認證後：健康檢查不帶帳密也要通過，頁面用 `DB_PASSWORD` 登入讀到初始化資料（Task 3 的 templates-smoke 與 e2e）。

---

### Task 1: 代理伺服器的 build secret

**Files:**
- Create: `backend/app/utils/proxy_secret_util.py`、`backend/tests/test_proxy_secret.py`
- Modify: `backend/app/utils/nexus_util.py`（抽出寫檔函式）、`backend/app/core/config.py`、`infra/compose.yaml`（api 服務的 environment）、`backend/app/services/publish_service.py`、`backend/tests/test_publish.py`

**Interfaces:**
- Produces:
  - `nexus_util.write_files(out_dir: Path, contents: Mapping[str, str]) -> dict[str, Path]`：原本 `write_secrets` 裡的 0600 寫檔邏輯原封不動搬過來，`write_secrets` 改為呼叫它。
  - `proxy_secret_util.SECRET_IDS = ("https_proxy", "no_proxy", "git_ssl_no_verify")`
  - `proxy_secret_util.render(https_proxy: str, no_proxy: str, git_ssl_no_verify: str) -> dict[str, str]`
  - `proxy_secret_util.write_secrets(out_dir: Path, https_proxy: str, no_proxy: str, git_ssl_no_verify: str) -> dict[str, Path]`
  - `proxy_secret_util.login_forms(proxy_url: str) -> set[str]`：網址沒有密碼時是空集合，否則包含網址中的原樣、解碼後、`quote(解碼後, safe="")` 與 `base64("使用者:密碼")` 四種寫法（使用者與密碼皆為解碼後的值），去掉空字串。
  - `Settings.git_ssl_no_verify: str`，讀環境變數 `GIT_SSL_NO_VERIFY`，預設空字串。compose 的 api 服務加上 `GIT_SSL_NO_VERIFY: ${GIT_SSL_NO_VERIFY:-}`。

- [ ] **Step 1: 寫失敗的測試**

`test_proxy_secret.py`：

```python
def test_render_without_proxy_is_all_empty():
    assert proxy_secret_util.render("", "", "") == {i: "" for i in proxy_secret_util.SECRET_IDS}

def test_render_passes_proxy_and_no_proxy():
    assert proxy_secret_util.render("http://p.example:3128", "nexus.example", "") == {
        "https_proxy": "http://p.example:3128", "no_proxy": "nexus.example", "git_ssl_no_verify": ""}

@pytest.mark.parametrize("value, expected", [("true", "true"), (" true ", "true"), ("", ""), ("false", ""), ("1", ""), ("TRUE", "")])
def test_git_ssl_no_verify_only_for_exact_true(value, expected):
    assert proxy_secret_util.render("", "", value)["git_ssl_no_verify"] == expected

def test_write_secrets_files_are_private(tmp_path):
    paths = proxy_secret_util.write_secrets(tmp_path / "s", "http://p.example:3128", "", "true")
    assert set(paths) == set(proxy_secret_util.SECRET_IDS)
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in paths.values())
    assert paths["https_proxy"].read_text() == "http://p.example:3128" and paths["git_ssl_no_verify"].read_text() == "true"

@pytest.mark.parametrize("url", ["", "http://p.example:3128", "http://user@p.example:3128"])
def test_login_forms_without_password(url):
    assert proxy_secret_util.login_forms(url) == set()

def test_login_forms_with_password():
    forms = proxy_secret_util.login_forms("http://u%40x:p%40ss%3A1@p.example:3128")
    assert {"p%40ss%3A1", "p@ss:1", base64.b64encode(b"u@x:p@ss:1").decode()} <= forms
```

`test_publish.py`：`FakeDocker.build` 在被呼叫時把每個 secret 檔的內容讀進 `self.secret_values`（temp 目錄在 build 結束後就刪除）。新增：

```python
def test_build_gets_proxy_secrets(db, monkeypatch):
    stub = dataclasses.replace(publish_service.get_settings(), upstream_https_proxy="http://p.example:3128",
                               upstream_no_proxy="n.example", git_ssl_no_verify="true")
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    _, docker = _publish(db)
    assert set(docker.secrets) == set(nexus_util.SECRET_IDS) | set(proxy_secret_util.SECRET_IDS)
    assert docker.secret_values["https_proxy"] == "http://p.example:3128"
    assert docker.secret_values["no_proxy"] == "n.example" and docker.secret_values["git_ssl_no_verify"] == "true"

def test_proxy_login_is_masked(db, monkeypatch):
    stub = dataclasses.replace(publish_service.get_settings(), upstream_https_proxy="http://u:pr0xy%40pw@p.example:3128")
    monkeypatch.setattr(publish_service, "get_settings", lambda: stub)
    auth = base64.b64encode(b"u:pr0xy@pw").decode()
    run, _ = _publish(db, ["via http://u:pr0xy%40pw@p.example:3128", "password pr0xy@pw", f"Proxy-Authorization: Basic {auth}"])
    assert run.status == "succeeded"
    assert "pr0xy" not in run.log and auth not in run.log
    assert "http://u:***@p.example:3128" in run.log
```

既有的 `test_build_log_has_no_credentials` 與 `test_no_nexus_no_notice` 斷言 `set(docker.secrets)` 的地方，改成 Nexus 與代理伺服器兩組 id 的聯集。

- [ ] **Step 2: 執行，確認失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k "'proxy_secret or publish or nexus'"`
Expected: `proxy_secret_util` 不存在而 ImportError，publish 的新測試 FAIL。

- [ ] **Step 3: 實作**

依 Interfaces 新增模組並修改設定與 compose。`publish_service.run_publish` 在處理 Nexus 帳密的同一處，把 `login_forms(upstream_http_proxy) | login_forms(upstream_https_proxy)` 依長度由長到短加進 `masked`。每個服務 build 時，`secrets` 再合併 `proxy_secret_util.write_secrets(Path(sec), settings.upstream_https_proxy, settings.upstream_no_proxy, settings.git_ssl_no_verify)`。`scenario_service` 不動。

- [ ] **Step 4: 執行，確認通過**

Run: 同 Step 2，再跑完整的 `sh <scratchpad>/vmtest.sh backend`
Expected: 全部 PASS（`test_nexus.py` 照舊通過，證明寫檔邏輯沒變）。

- [ ] **Step 5: Commit**

```bash
git add backend/ infra/compose.yaml
git commit -m "feat(publish): pass the company proxy to challenge builds as BuildKit secrets"
```

### Task 2: `nginx-php-mongo` 範本

**Files:**
- Create（都在 `backend/templates/nginx-php-mongo/`）：`template.yml`、`web/Dockerfile`、`web/default.conf`、`php/Dockerfile`、`php/entrypoint.sh`、`db/Dockerfile`、`db/healthcheck.sh`、`shared/app/index.php`、`shared/app/composer.json`、`shared/db/init.js`
- Modify: `backend/tests/test_templates.py`

**Interfaces:**
- Consumes: Task 1 的三個 secret id。

- [ ] **Step 1: 寫失敗的測試**

`test_templates.py` 的 `NAMES` 加上 `"nginx-php-mongo"`（清單與往返測試因此涵蓋新範本），並新增：

```python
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
```

- [ ] **Step 2: 執行，確認失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k templates`
Expected: 新範本不存在，相關測試 FAIL。

- [ ] **Step 3: 建立範本**

- `template.yml`：`description: nginx, PHP-FPM with composer and MongoDB, three containers; site and composer.json in shared/app (packages from GitHub, Packagist off), init scripts in shared/db; the instance link appears once db is healthy (up to the wait set on the settings page)`。其餘照 Global Constraints 與 spec 的表格：`scenario: multi`、`protocol: http`、`instance.memory: 512m`、三個服務與它們的 env。
- `web/Dockerfile`、`php/entrypoint.sh`：照抄 `nginx-php-db` 的同名檔。
- `web/default.conf`：照抄 `nginx-php-db` 的，在 `location /` 之前加上 `location ^~ /vendor/ { return 404; }` 與 `location ~ ^/composer\.(json|lock)$ { return 404; }`，並加一行註解說明 `^~` 讓 `vendor/` 底下的 `.php` 也不會交給 PHP。
- `php/Dockerfile`（安全相關，照這份寫）：

```dockerfile
FROM composer:2 AS composer

FROM csftech/php-ext:8.6-fpm-alpine AS vendor
COPY --from=composer /usr/bin/composer /usr/local/bin/composer
# git for composer's GitHub repositories: the company Nexus when the publish provides it, the official source otherwise
RUN --mount=type=secret,id=nexus_apk,env=NEXUS_APK,required=false,mode=0444 \
    set -- git; \
    if [ -z "${NEXUS_APK:-}" ]; then apk add --no-cache "$@"; \
    else v="$(cut -d. -f1,2 /etc/alpine-release)"; \
      apk add --no-cache --no-logfile --repositories-file /dev/null -X "$NEXUS_APK/v$v/main" -X "$NEXUS_APK/v$v/community" "$@"; fi
WORKDIR /app
COPY shared/app/composer.json shared/app/composer.lock* ./
# GitHub through the company proxy when the publish provides it. git skips TLS checks whenever
# GIT_SSL_NO_VERIFY is set at all (even empty), so keep it only for "true".
RUN --mount=type=secret,id=https_proxy,env=https_proxy,required=false \
    --mount=type=secret,id=no_proxy,env=no_proxy,required=false \
    --mount=type=secret,id=git_ssl_no_verify,env=GIT_SSL_NO_VERIFY,required=false \
    [ "${GIT_SSL_NO_VERIFY:-}" = true ] || unset GIT_SSL_NO_VERIFY; \
    COMPOSER_ALLOW_SUPERUSER=1 composer install --no-dev --no-interaction --no-progress --prefer-source --optimize-autoloader \
    && find vendor -name .git -type d -prune -exec rm -rf {} +

FROM csftech/php-ext:8.6-fpm-alpine
RUN printf '[www]\nclear_env = no\n' > /usr/local/etc/php-fpm.d/zz-env.conf
COPY entrypoint.sh /entrypoint.sh
COPY shared/app/ /app/
COPY --from=vendor /app/vendor/ /app/vendor/
ENTRYPOINT ["sh", "/entrypoint.sh"]
CMD ["php-fpm"]
```

- `db/Dockerfile`：`FROM mongo:8`，`COPY shared/db/ /docker-entrypoint-initdb.d/`，`COPY healthcheck.sh /usr/local/bin/healthcheck.sh`，`HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["sh", "/usr/local/bin/healthcheck.sh"]`。
- `db/healthcheck.sh`：取 `hostname -i` 的第一個位址，執行 `mongosh --quiet --host <位址> --eval 'db.adminCommand({ ping: 1 }).ok'`，輸出剛好是 `1` 才回傳 0。註解說明：初始化期間臨時的 mongod 只聽 127.0.0.1，所以用容器自己的位址問，要等初始化完成才會成功，而 `ping` 不需要登入。
- `shared/app/composer.json`：內容等於 Task 2 測試的斷言，四個 repository 依序是 mongo-php-library、php-fig/log、polyfill-php84、polyfill-php85。
- `shared/app/index.php`：開頭註解比照 `nginx-php-db`（flag 在 `/flag.txt`，MongoDB 的主機 `db`、使用者 `root`、密碼在 `DB_PASSWORD`、資料庫 `app`），`require __DIR__ . '/vendor/autoload.php'`，用 `MongoDB\Client('mongodb://db:27017', ['username' => 'root', 'password' => getenv('DB_PASSWORD'), 'authSource' => 'admin'])` 讀 `app.notes`，每筆以 `htmlspecialchars` 輸出 `body` 加換行。
- `shared/db/init.js`：`db.notes.insertOne({ body: "Replace this note with your challenge data." });`

- [ ] **Step 4: 執行，確認通過**

Run: `sh <scratchpad>/vmtest.sh backend -k templates`，再跑完整的 `sh <scratchpad>/vmtest.sh backend`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend/templates/nginx-php-mongo backend/tests/test_templates.py
git commit -m "feat(templates): nginx-php-mongo with composer from GitHub"
```

### Task 3: templates-smoke 與 e2e

**Files:**
- Modify: `tests/templates-smoke.sh`、`tests/e2e/test_webapp.py`

**Interfaces:**
- Consumes: Task 1 的 secret id 與「只有 `true` 才傳」的規則，Task 2 的範本。

- [ ] **Step 1: 寫測試**

- templates-smoke：
  - 在寫 Nexus secret 的地方之後，另外在 `$sec` 寫三個代理伺服器 secret 檔：`https_proxy` 取 `HTTPS_PROXY`（沒有時取 `https_proxy`），`no_proxy` 同理，`git_ssl_no_verify` 只有 `GIT_SSL_NO_VERIFY` 為 `true` 時才寫 `true`，否則空檔。`build()` 多帶這三個 `--secret`。
  - 新增 `nginx-php-mongo` 一段，寫法比照 `nginx-php-db`：db 帶三個 MongoDB env 與 network alias `db`；php 帶 `FLAG` 與 `DB_PASSWORD=change-me`，掛載 volume；web 以唯讀、`volume-nocopy` 掛同一個 volume。
  - 檢查項目，每項 PASS 或 FAIL 一行：
    - db 在 180 秒內變成 healthy。
    - db healthy 後，首頁回 200 且內容包含 `Replace this note with your challenge data.`。
    - `/vendor/autoload.php`、`/vendor/composer/installed.json`、`/composer.json` 都回 404。
    - php 容器的 `/flag.txt` 內容正確。
    - 加上 `noflag nginx-php-mongo php`。
- e2e：在 `test_multi_template_publish` 之後新增 `test_mongo_template_publish(web, admin, new_challenge, register_user)`。
  - 建立 `nginx-php-mongo` 題目、發佈、讓一個新使用者啟動 instance。
  - 斷言設定頁的等候上限大於 0，寫法同 `nginx-php-db` 的測試。
  - 連結出現後只請求一次首頁：要回 200，且包含 `Replace this note with your challenge data.`。
  - `/composer.json` 要回 404。

- [ ] **Step 2: 執行**

Run: `sh <scratchpad>/vmtest.sh smoke`，以及 `python -m py_compile tests/e2e/test_webapp.py`
Expected: smoke 最後一行 `ALL PASS`，新的 nginx-php-mongo 各項都是 PASS（dev VM 直接上網，三個代理伺服器 secret 都是空的）。e2e 由 controller 在 Task 5 執行。

- [ ] **Step 3: Commit**

```bash
git add tests/templates-smoke.sh tests/e2e/test_webapp.py
git commit -m "test: smoke and e2e for nginx-php-mongo"
```

### Task 4: 文件（中英文）

**Files:**
- Modify: `docs/en/install.md`、`docs/zh-TW/install.md`、`docs/en/authoring.md`、`docs/zh-TW/authoring.md`、`docs/en/security.md`、`docs/zh-TW/security.md`

- [ ] **Step 1: 改寫**

- install「The proxy」一節：
  - 改寫「The build's `RUN` steps never see it.」與「The packages that image builds install ... never go through the proxy.」兩處，說明三件事：
    - 發佈題目時，每個服務的 build 會拿到 `https_proxy`、`no_proxy`、`git_ssl_no_verify` 三個 BuildKit secret，只有掛載它們的步驟才會經過代理伺服器。
    - `nginx-php-mongo` 只在 composer 那一步掛載，用來連 GitHub。
    - apk、pip、npm、Go 照舊從 Nexus 取得，情境程式的 build 不會拿到這些 secret。
  - 表格的 `HTTP_PROXY…` 那列，用途加上「發佈題目時的代理伺服器 secret」。
  - `GIT_SSL_NO_VERIFY` 的說明加上：它也決定 `git_ssl_no_verify` secret，只有值剛好是 `true` 才生效。
  - 最後一句「執行中的題目容器拿不到代理伺服器」保留。
- authoring：
  - 範本表格加一列 `nginx-php-mongo`（multi）。
  - 仿照「Notes on `nginx-php-db`」新增一段說明，涵蓋：
    - 檔案位置，以及 `composer.json` 必須存在：沒有套件時留一個只停用 Packagist 的最小檔案。
    - Packagist 停用，每個直接與間接相依的套件都要列成 GitHub 的 vcs repository，並設 `"no-api": true`。
    - 舊 Lab 的 `composer.lock` 可以一起放進來，lock 過期的警告無害。
    - 玩家讀不到 `vendor/` 與 composer 檔案。
    - 帳密是 `root`／`change-me`，改密碼時 db 與 php 兩個服務的 env 要一起改。
    - 初始化腳本可以是 `.js` 或 `.sh`，要寫入 flag 時用 `.sh` 讀 `FLAG`。
    - 連結會等 db healthy 才出現。
    - 需要 PHP 8.3 時，把兩個 `FROM csftech/php-ext:8.6-fpm-alpine` 一起改成 8.3。
  - 在「Using Nexus in your own Dockerfile」之後新增一節「Using the company proxy in your own Dockerfile」，內容：
    - 附上三個 `--mount=type=secret` 與 `GIT_SSL_NO_VERIFY` 防護那一行的範例。
    - 沒有代理伺服器時這三個 secret 都是空的。
    - 掛載的步驟讀得到代理伺服器網址，所以建議使用不含帳密的網址。
    - 發佈記錄會遮蔽網址裡的密碼。
- security：補上一段：
  - 題目 build 的步驟可以經代理伺服器連上外部網路，前提是它掛載了這些 secret。
  - 能改 Dockerfile 的只有 web app 管理員。
  - 發佈記錄會遮蔽代理伺服器的密碼。
  - 執行中的題目容器照舊拿不到代理伺服器。

- [ ] **Step 2: 檢查**

Run: `python tests/docs-check.py`
Expected: `docs check: OK`

- [ ] **Step 3: Commit**

```bash
git add docs/en docs/zh-TW
git commit -m "docs: nginx-php-mongo, composer from GitHub and the proxy secrets of challenge builds"
```

### Task 5: VM 驗收（controller 執行）

- [ ] 原地升級，確認沒有重新產生密碼。
- [ ] `sh <scratchpad>/vmtest.sh smoke`：`ALL PASS`。
- [ ] 完整 e2e，含新的 `test_mongo_template_publish`。等候上限跑之前暫時改成 30，跑完改回使用者設定的 0。
- [ ] 代理伺服器實際路徑：
  - 在 VM 上啟動會攔截 TLS、需要登入的 mitmproxy 容器，用指向它的三個 secret 手動 build 範本的 php 服務。
  - 帶 `GIT_SSL_NO_VERIFY=true` 時，build 要成功，mitmproxy 的記錄要看得到 github.com。
  - 不帶時，build 要因 TLS 檢查失敗。
  - VM 安裝本身的代理伺服器設定不動，驗收完把 mitmproxy 容器與暫存檔清掉。

### Task 6: 資安檢查（controller 執行）

- [ ] 在最終審查與修正之後、開 PR 之前，對整個分支做資安檢查。範圍照 spec「使用者已決定的事」：代理伺服器 secret 的傳遞、發佈記錄的遮蔽、nginx 擋 `vendor/` 與 composer 檔案的規則。
- [ ] 發現的問題各自先寫出重現的測試，再修正，最後重跑受影響的檢查。
