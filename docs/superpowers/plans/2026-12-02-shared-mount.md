# 共用資料夾改為執行時掛載 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 多容器題目的服務可以在執行時唯讀掛載另一個服務的路徑，`nginx-php-db` 範本的網站只存在 php 的 image 裡。

**Architecture:** 後端 `ServiceSpec` 多一個 `mount`（`<來源服務>:<路徑>`），發布時由 `build_additional` 轉成服務設定裡的 `{"from", "path"}`。多容器情境（Go／Pulumi）為每組（來源、路徑）建立一個以實例 identity 命名的 Docker volume，來源容器先建立並以讀寫方式掛載，掛載方以唯讀方式掛載，排在來源容器之後建立。範本的 web 改用 `mount: php:/app`，編輯頁每個服務多一組掛載設定。

**Tech Stack:** Python 3／FastAPI／Pydantic 2、Go 1.27／pulumi-docker v5.3.0／Pulumi SDK v3.274（mock 測試）、Next.js 16／next-intl、POSIX sh（smoke 與 e2e runner）、pytest。

**Spec:** `docs/superpowers/specs/2026-12-02-shared-mount-design.md`

## Global Constraints

- `mount` 格式為 `<來源服務>:<絕對路徑>`，例如 `php:/app`。來源服務名稱符合 `^[a-z0-9-]+$`，路徑符合 `^(/[A-Za-z0-9._-]+)+$`、正規化後不變（Python `posixpath.normpath`、Go `path.Clean`）、不含 `..`，所以 `/` 與含 `:` 的路徑都不行。
- 跨服務規則：來源必須是同一題的另一個服務、不能掛自己、來源本身沒有 `mount`（不支援鏈）、只有 `multi` 情境可以用。任何服務（包括現成 image）都可以當掛載方或來源。後端（Pydantic）與情境（Go `ParseMulti`）套用同一組規則，錯誤訊息都含 `mount`。
- `mount` 為 `None` 時，`dump_challenge_yml` 與 `content_hash` 都省略這個欄位。`mount` 不影響建置與 `service_hash`。
- 服務設定 JSON（`additional["services"]`）只在有掛載時多一個 `"mount": {"from": "<來源>", "path": "<路徑>"}`。
- volume：每組不同的（來源、路徑）一個，Docker 名稱 `challenge-<identity>-<來源>-<h>`，Pulumi 資源名稱 `volume-<來源>-<h>`，`h` 是 `sha256(<來源服務的 image> + "\n" + <路徑>)` 十六進位的前 12 個字元，所以來源 image 改變時 volume 會換新。來源容器以讀寫方式掛在該路徑，掛載方以唯讀方式掛在同一路徑並 `DependsOn` 來源容器。容器的 `VolumeName` 一律用 volume 資源的 `Name` output，刪除實例時才會先刪容器再刪 volume。
- 沒有 `mount` 的題目，產生的 Pulumi 資源與現在完全相同。
- 範本 `nginx-php-db`：web 拿掉 `shared: true`、加上 `mount: php:/app`，Dockerfile 只 COPY `default.conf`，php 與 db 不變。
- 分層為 routes → services → repositories／clients，模組以帶後綴的名稱匯入，不用 `as`。前端文字走 next-intl，兩個語系的鍵一致。README_ZH-TW 用台灣用語，風格同現有段落。
- 不新增相依套件。測試只用假帳密。commit 結尾加上實作者自己模型的 `Co-Authored-By`，LF，不 push。
- 測試都在 dev VM 上以 aps 執行：後端 `sh backend/tests/run.sh`，Go `docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...`，前端 `docker build frontend`，範本 `sh tests/templates-smoke.sh`。

## Review Focus

- 實例執行中重新發布：來源 image 改變時 volume 跟著換新，執行中的實例拿到新網站，不會沿用舊 volume（Task 2 的 volume 名稱測試、Task 3 的 e2e）。
- 掛載方排在來源前面（範本就是 web、php、db 的順序）：來源容器仍先建立，volume 的內容來自來源 image（Task 2）。
- 刪除實例：容器先刪、volume 後刪，e2e 清理後不留下 `challenge-*` volume（Task 2 的相依測試、Task 3 的 e2e runner）。
- 編輯頁把來源服務改名或刪除：存檔時丟掉失效的掛載，不會因為來源不存在而存不進去（Task 4）。
- Git 匯入或備份帶進格式錯誤的掛載（`php:/app:ro`、`php:app`、`PHP:/app`）：解析時就被擋下，不會送到 Docker（Task 1、Task 2）。

---

### Task 1: 後端資料格式與發布設定

**Files:**
- Modify: `backend/app/schemas/challenge_schema.py`（`ServiceSpec`、`ChallengeMeta._services`、`dump_challenge_yml`）、`backend/app/utils/hash_util.py`（`content_hash`）、`backend/app/services/publish_service.py`（`build_additional`）
- Test: `backend/tests/test_challenge_format.py`、`backend/tests/test_hashing.py`、`backend/tests/test_publish.py`

**Interfaces:**
- Produces: `ServiceSpec.mount: str | None = None`（放在 `shared` 之後）。`build_additional` 的多容器服務項目在有掛載時多 `"mount": {"from": str, "path": str}`。

- [ ] **Step 1: 寫測試**

```python
# test_challenge_format.py：MULTI 是 multi 情境的 challenge.yml，services 為 web（entry、port 80、mount "php:/app"）與 php
def test_mount_roundtrip():            # dump 含 b"mount: php:/app"；parse(dump) == meta
def test_dump_omits_mount_none():      # SPEC 的 dump 不含 b"mount"
@pytest.mark.parametrize("m", ["php:app", "php:/", "php:/a/../b", "php:/a/./b", "php:/app/", "php:/app:ro",
                               "php:/a b", "php", "PHP:/app", ":/app", "php:/a..b", "php://app"])
def test_mount_rejects_bad_format(m):  # ServiceSpec(name="web", mount=m) → ValidationError, match="mount"
@pytest.mark.parametrize("case", ["missing source", "self", "chain", "single"])
def test_mount_rejects_bad_source(case):  # 來源不存在、web 掛 web:/app、php 也有 mount、single 情境 → ValidationError, match="mount"

# test_hashing.py
def test_content_hash_changes_with_mount():  # META 的服務以 model_copy 加上 mount → hash 不同；既有的固定 hash 測試不改且仍通過

# test_publish.py
def test_build_additional_mount(db):  # nginx-php-db 題目的 web 以 model_copy 設 mount="php:/app"
    # svcs["web"]["mount"] == {"from": "php", "path": "/app"}；"mount" not in svcs["php"]
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_challenge_format.py tests/test_hashing.py tests/test_publish.py`
Expected: 新測試 FAIL。

- [ ] **Step 3: 實作**

- `ServiceSpec`：`mount` 欄位與格式驗證（`field_validator`）。
- `ChallengeMeta._services`：跨服務規則，來源以第一個 `:` 切開。
- `dump_challenge_yml`、`content_hash`：`mount` 為 `None` 時刪掉，寫法同 `shared`。
- `build_additional`：有 `mount` 時加上 `{"from", "path"}`。

- [ ] **Step 4: 跑測試確認通過**

Run: `sh backend/tests/run.sh`
Expected: 全部 PASS，`test_content_hash_unchanged_for_existing_challenges` 的固定值不變。

- [ ] **Step 5: Commit**

```bash
git add backend
git commit -m "feat(schema): let a multi-container service mount another service's path"
```

### Task 2: 多容器情境建立 volume 並掛載

**Files:**
- Modify: `infra/scenarios/internal/scenario/config.go`（`Service`、`ParseMulti`）、`infra/scenarios/multi/main.go`（`deploy`）
- Test: `infra/scenarios/internal/scenario/config_test.go`、`infra/scenarios/multi/main_test.go`

**Interfaces:**
- Consumes: Task 1 的服務設定 JSON `"mount": {"from", "path"}`。
- Produces: ``type Mount struct { From string `json:"from"`; Path string `json:"path"` }``，``Service.Mount *Mount `json:"mount,omitempty"` ``。

- [ ] **Step 1: 寫測試**

```go
// config_test.go
func TestParseMultiMount(t *testing.T)        // web 帶 {"from":"php","path":"/app"} → Mount == &Mount{From: "php", Path: "/app"}；其他服務 Mount == nil
func TestParseMultiRejectsMount(t *testing.T) // 表格：來源不存在、掛自己、鏈、"app"、"/"、"/a/../b"、"/a/./b"、"/app/"、"/a:b"、"/a..b"、""；每個 assert.ErrorContains(t, err, "mount")

// main_test.go：rec 多記 name（a.Name）與 deps（a.RegisterRPC.GetDependencies()，RegisterRPC 為 nil 時留空）
// 設定：web（entry、mount php:/app，排第一個）、php（image "p:1"）、db、cache（mount php:/app）
func TestMultiMountSharesOneVolume(t *testing.T)
    // 恰好一個 docker:index/volume:Volume，name == "challenge-"+identity+"-php-"+hex(sha256("p:1\n/app"))[:12]
    // php 的 volumes == [{volumeName: 該名稱, containerPath: "/app"}]，readOnly 為 false 或未設
    // web 與 cache 的 volumes == [{volumeName: 該名稱, containerPath: "/app", readOnly: true}]
    // web 與 cache 的 deps 含以 "::container-php" 結尾的 URN 與該 volume 的 URN；php 的 deps 含該 volume 的 URN；db 沒有 volumes
func TestMultiVolumeFollowsSourceImage(t *testing.T) // php image 改成 "p:2" → volume 名稱不同
func TestMultiNoMountNoVolume(t *testing.T)          // base() → 沒有 Volume 資源，也沒有容器帶 volumes
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...`
Expected: 新測試 FAIL（編譯錯誤或斷言失敗）。

- [ ] **Step 3: 實作**

- `ParseMulti`：現有迴圈之後檢查掛載規則（Global Constraints）。
- `deploy`：依服務順序為每組（來源、路徑）建立 volume，容器則分兩輪建立，沒有 `mount` 的先、有 `mount` 的後，並記下名稱對應的容器。來源容器的 `Volumes` 列出它被掛載的每一組（依路徑排序），掛載方加上唯讀的那一組與 `pulumi.DependsOn` 來源容器。append 前先複製一份 `opts`，避免迴圈裡共用底層陣列。

- [ ] **Step 4: 跑測試確認通過**

Run: `docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...`
Expected: 全部 PASS，既有測試不改。

- [ ] **Step 5: Commit**

```bash
git add infra/scenarios
git commit -m "feat(scenarios): mount a service's path into others through a per-instance volume"
```

### Task 3: 範本、smoke、e2e 與 README

**Files:**
- Modify: `backend/templates/nginx-php-db/template.yml`（web、`description`）、`backend/templates/nginx-php-db/web/Dockerfile`、`backend/tests/test_templates.py`（`test_nginx_php_db_shares_site_and_sql`）、`tests/templates-smoke.sh`、`tests/e2e/test_webapp.py`（`test_multi_template_publish`）、`tests/e2e/run.sh`、`README.md`、`README_ZH-TW.md`

**Interfaces:**
- Consumes: Task 1 的 `ServiceSpec.mount`。

- [ ] **Step 1: 寫測試**

- `test_nginx_php_db_shares_site_and_sql`：web 的 `mount == "php:/app"` 且 `shared is False`，php、db 的 `shared is True`，`files["services/web/Dockerfile"]` 不含 `b"shared/"`。
- smoke 的 nginx-php-db 區塊：建立帶 `cs-smoke=$sfx` label 的 volume，php 以 `-v <vol>:/app`、web 以 `-v <vol>:/app:ro` 啟動（php 先）。現有的檢查全部保留，另加三項：
  - `PASS nginx-php-db web image has no site copy`：web image 的 `/app` 不存在或是空的。
  - `PASS nginx-php-db web sees files php writes at runtime`：`docker exec` 在 php 寫入 `/app/rt.txt`，`probe http://web/rt.txt` 回傳同樣內容。
  - `PASS nginx-php-db web mount is read-only`：在 web 容器內 `touch /app/x` 失敗。
  - `cleanup()` 刪掉同 label 的 volume。
- e2e `test_multi_template_publish`：把 dave 的實例網址存起來，重新發布後 `get_until(dave + "/s.css", "body{}")`，確認執行中的實例拿到新內容。
- `tests/e2e/run.sh`：現有的容器檢查之後，再檢查 `docker volume ls -q --filter name='^challenge-'` 為空，否則列出並 exit 1，成功訊息改成 `no challenge-* containers or volumes left`。

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_templates.py` 與 `sh tests/templates-smoke.sh`
Expected: FAIL（範本還沒改，web image 仍帶網站）。

- [ ] **Step 3: 實作**

- 範本：
  - web 改成 `mount: php:/app`，並拿掉 `shared: true`。
  - web 的 Dockerfile 刪掉 `COPY shared/app/ /app/`。
  - `description` 改成 `nginx, PHP-FPM and MariaDB, three containers; site in shared/app (in the php image, mounted read-only by nginx), init SQL in shared/db`。
- README 英文與中文：
  - 共用資料夾段落之後加一段說明掛載：用途（內容只放在來源服務的 image，其他服務在執行時唯讀掛載）、寫法（編輯頁的「掛載」，或 `challenge.yml` 的 `mount: php:/app`）、規則（只有多容器題目、一個服務只掛一個來源、不能鏈）、每個實例各有一份且刪除實例時一起刪除、PHP 執行時寫入的檔案 nginx 也看得到（來源方的 Dockerfile 要把那個資料夾的擁有者改成 PHP 執行的使用者，例如 `www-data`）、來源 image 在該路徑沒有內容時 volume 是空的、和 `shared` 的差別。
  - 範本表格的 `nginx-php-db`：最後一句（各自複製、nginx 看不到 PHP 寫入的檔案）改成網站只在 php 的 image，nginx 在執行時唯讀掛載 `/app`。
  - e2e 說明：清理後檢查不留下 `challenge-*` 容器與 volume。

- [ ] **Step 4: 跑測試確認通過**

Run: `sh backend/tests/run.sh` 與 `sh tests/templates-smoke.sh`
Expected: 全部 PASS。e2e 在 Task 5 驗收時執行。

- [ ] **Step 5: Commit**

```bash
git add backend tests README.md README_ZH-TW.md
git commit -m "feat(templates): nginx-php-db serves the php site through a read-only mount"
```

### Task 4: 編輯頁的掛載設定

**Files:**
- Create: `frontend/lib/mount.ts`、`frontend/lib/mount.test.ts`
- Modify: `frontend/lib/api.ts`（`Service`）、`frontend/app/c/[slug]/page.tsx`（`SvcForm`、`toForm`、`toMeta`、服務列、新增服務的預設值）、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes: Task 1 的 `mount`，API 型別為 `Service.mount: string | null`。
- Produces: `splitMount(mount: string | null): { from: string; path: string }`、`joinMount(from: string, path: string, others: string[]): string | null`。

- [ ] **Step 1: 寫測試**（`lib/mount.test.ts`，寫法同 `lib/tree.test.ts`）

```ts
splitMount("php:/app")                  // { from: "php", path: "/app" }
splitMount(null)                        // { from: "", path: "/app" }
joinMount("php", "/app", ["php", "db"]) // "php:/app"
joinMount("php", " /srv ", ["php"])     // "php:/srv"
joinMount("php", "/app", ["db"])        // null：來源改名或刪除
joinMount("", "/app", ["php"])          // null
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `docker build frontend`
Expected: FAIL（`lib/mount.ts` 不存在）。

- [ ] **Step 3: 實作**

- `Service` 加 `mount: string | null`，`SvcForm` 加 `mountFrom`、`mountPath`。`toMeta` 用 `joinMount`，`others` 是表單裡其他服務的名稱。
- 服務列（只在 `meta.scenario === "multi"` 時顯示）：`{t("mount")}` 下拉選單，第一項是 `{t("mountNone")}`（值為空字串），其餘是其他服務的名稱，目前的來源不在選項裡時顯示為不掛載。選了來源才顯示路徑欄位，選來源時路徑若是空的就填入 `/app`。這一組加上 `title={t("mountHint")}`。
- 翻譯，和 `useShared` 放在同一層：

| key | en | zh-TW |
|---|---|---|
| `mount` | Mount | 掛載 |
| `mountNone` | No mount | 不掛載 |
| `mountHint` | Mounts this path of the chosen service read-only while the instance runs | 實例執行時，唯讀掛載所選服務在這個路徑的內容 |

- [ ] **Step 4: 跑測試確認通過**

Run: `docker build frontend`
Expected: typecheck、node 測試與 next build 全部通過。

- [ ] **Step 5: Commit**

```bash
git add frontend
git commit -m "feat(web): pick a mount source and path for each service"
```

### Task 5: 驗收（由 controller 執行）

- [ ] 整體審查與修正後，用最強模型、最高 effort 做資安檢測，範圍包括從 PUT、備份與 Git 匯入進來的 `mount` 驗證、情境的設定解析，以及實例之間的 volume 隔離。
- [ ] VM 升級前：在目前安裝的版本上，用舊的 `nginx-php-db` 範本建立並發布一題。
- [ ] VM：分支原地升級 `sudo ./install.sh` rc 0（scenario 重建）。後端、Go、前端與 smoke 在最終版本各跑一次。e2e 全數通過，包括 dave 的實例在重新發布後拿到新的 `s.css`，以及清理後沒有 `challenge-*` 容器與 volume。只有 dave 那項失敗時，在 main 上做同樣的檢查，如果 main 也不會更新執行中的實例，就拿掉這項斷言並記錄 ruling。
- [ ] 升級前建立的那一題重新發布並開實例，頁面正常。
- [ ] 大小：建立一題 `nginx-php-db`，在 `shared/app/` 放約 20 MB 的隨機檔案後發布。web image 與 `nginx:1.30-alpine` 的大小差距小於 1 MB，php image 至少大 20 MB，開實例後經由 nginx 下載那個檔案，sha256 也要相同。
- [ ] 刪除驗收用的題目與 VM 上的測試副本。
