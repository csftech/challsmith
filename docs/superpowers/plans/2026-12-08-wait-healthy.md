# 容器 healthy 之後才給連結 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** image 有 HEALTHCHECK 的容器 healthy 之後才給 instance 連結，最多等設定頁設定的秒數（預設 30 秒），等不到也照樣給連結；`nginx-php-db` 的 db 預設帶 HEALTHCHECK。

**Architecture:** 等候上限由設定頁寫進主機設定目錄的 `wait-timeout` 檔（和監聽位址同一個目錄）。single 與 multi 情境程式每次部署時讀取它，所有容器建立後、產生連結前，每秒透過 Docker socket 查容器的健康狀態，等到沒有容器需要再等或上限到了，就產生連結。不使用 Pulumi docker 的 `wait`，發佈時也不偵測 HEALTHCHECK。

**Tech Stack:** Python 3／FastAPI／Pydantic 2、Go 1.27／pulumi-docker v5.3.0（Docker Engine API over unix socket，只用標準函式庫）、Next.js 16／next-intl、pytest、node:test、shell（templates-smoke、e2e）。

**Spec:** `docs/superpowers/specs/2026-12-08-wait-healthy-design.md`

## Global Constraints

- 等候規則：只有「還在執行（`State.Running`）、健康狀態是 `starting`」的容器會繼續等。沒有 HEALTHCHECK（沒有 `State.Health`）、`healthy`、`unhealthy`、已停止、查詢失敗的容器不再等。上限到了就不再等其餘容器。檢查間隔 1 秒。
- 不論等候結果如何都產生連結，部署不會因為等候而失敗。沒等到 healthy 的容器，用 `req.Ctx.Log.Warn` 留一行警告，格式為 `<服務名稱>: <原因>`。
- 等候上限：0 到 120 的整數秒，預設 30，0 代表不等候（完全不查 Docker）。存在設定目錄（後端 `get_settings().network_dir`，情境程式 `scenario.NetworkDir`，主機上是 `/etc/challsmith/net`）的 `wait-timeout` 檔，內容是秒數加換行，寫入方式和 `listen` 相同（同目錄暫存檔再 `os.replace`，權限 0644）。檔案不存在、空白、內容不是 0 到 120 的整數時，後端與情境程式一律當作 30。
- API：`GET /settings/instance-start` 回 `{"wait_seconds": 30}`；`PUT /settings/instance-start` 收 `{"wait_seconds": <int>}`，超出 0 到 120 時回 400、`code` 為 `invalid_wait_seconds`；不是整數（含布林值、字串、小數）時由 FastAPI 回 422（body 欄位用 `StrictInt`）。
- Docker 狀態查詢：`GET http://docker/containers/<id>/json`，經由 unix socket `/var/run/docker.sock`，單次查詢逾時 5 秒，讀 `State.Running` 與 `State.Health.Status`。
- 不使用 Pulumi docker 的 `wait`／`waitTimeout`；不調整容器啟動順序；發佈時不偵測 HEALTHCHECK，服務設定沒有 `wait` 鍵。
- 範本 db 的 HEALTHCHECK 一字不差：`HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["healthcheck.sh", "--connect", "--innodb_initialized"]`
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式；註解只寫程式看不出的原因。分層為 routes → services → repositories，模組以帶後綴的名稱匯入，不用 `as`。
- 前端文字走 next-intl，兩個語系的鍵一致，文字照 Task 8 一字不差。文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`；zh-TW 用台灣用語與專案用詞（「發佈」「instance」「出題者」「scenario」）。
- 公開 repo 不能出現 VM 的真實 IP 或帳密；測試只用假資料。
- commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`（`<scratchpad>` 由 controller 提供完整路徑），只有 controller 執行 install.sh 與 e2e。

## Review Focus

- 設定檔被手動改壞（例如 `abc`、`999`）：設定頁顯示 30，instance 照常啟動並以 30 秒為上限（Task 6、7 的測試）。
- 容器在等候期間停止（例如 db 初始化失敗而結束）：立刻不再等，連結照常給，記錄有警告（Task 7 的測試）。
- Docker socket 查不到（路徑或權限）：不再等，連結照常給，部署不失敗（Task 7 的測試）。
- 重新發佈時 instance 原地更新：沒有被重建、已經 healthy 的容器等候立即結束；被重建的 db 等到 healthy 或上限（Task 11 的 e2e）。
- 上限設 0：完全不查 Docker，行為和這次改動前相同（Task 7 的測試、Task 11）。

---

## 已完成與已被取代的工作

- Task 1（commit 441033f，發佈時偵測 HEALTHCHECK、送出 `"wait": true`）：由 Task 6 撤銷。
- Task 2（commit 5a5c73d，Pulumi `Wait` 與 `WaitTimeout: 180`）：由 Task 7 撤銷並改寫。
- Task 3（commit b28f238，範本 db 的 HEALTHCHECK 與 smoke 檢查）：保留，Task 9 微調。
- Task 4（commit 377a646，文件）：由 Task 10 依新設計改寫。
- Task 5（VM 驗收）：由 Task 11 取代。

### Task 6: 後端：撤銷發佈時偵測，新增等候上限設定

**Files:**
- Revert: commit `441033f`
- Create: `backend/app/utils/file_util.py`、`backend/app/services/startup_service.py`、`backend/app/schemas/startup_schema.py`、`backend/app/api/routes/startup.py`
- Modify: `backend/app/services/network_service.py`（`_write_listen` 改用 `file_util.write_atomic`，行為不變）、`backend/app/main.py`（註冊 router，和 `network.router` 一樣需要登入）、`backend/app/services/errors.py`（docstring 的 code 清單加 `settings: invalid_wait_seconds`）
- Test: 新增 `backend/tests/test_startup.py`（`net_dir` fixture 照 `backend/tests/test_network.py` 的寫法），既有 `test_network.py` 不改

**Interfaces:**
- Produces：

```python
# file_util.py
def write_atomic(path: Path, text: str) -> None      # 同目錄暫存檔 + os.replace，權限 0644

# startup_service.py
DEFAULT_WAIT_SECONDS = 30
MAX_WAIT_SECONDS = 120
def get_instance_start() -> dict                     # {"wait_seconds": int}
def put_instance_start(wait_seconds: int) -> dict    # 同上；超出範圍 BadRequest(code="invalid_wait_seconds")

# startup_schema.py
class InstanceStartBody(BaseModel):
    wait_seconds: StrictInt
```

- [ ] **Step 1:** `git revert --no-edit 441033f`，`sh <scratchpad>/vmtest.sh backend` 全部通過。
- [ ] **Step 2: 寫測試**（`test_startup.py`）：
  - `test_wait_default`：沒有檔案時 GET 回 `{"wait_seconds": 30}`。
  - `test_put_wait_writes_file`：PUT 0 與 120 各自回傳該值，檔案內容是 `"0\n"`／`"120\n"`，權限 0644，之後 GET 回同樣的值。
  - `test_put_wait_rejects_range`：PUT 121 與 -1 回 400，`code == "invalid_wait_seconds"`，檔案沒有被寫入。
  - `test_put_wait_rejects_type`：PUT `"30"`、`30.5`、`true` 回 422。
  - `test_get_wait_bad_file`：檔案內容 `abc`、`999`、`-5`、空白時 GET 回 30。
  - `test_wait_requires_session`：沒有登入時 GET 被拒，照 `test_network_requires_session`。
- [ ] **Step 3: `sh <scratchpad>/vmtest.sh backend -k "wait"` 新測試失敗。**
- [ ] **Step 4: 實作** 上述 Interfaces；`get_instance_start` 讀檔時只接受 `0` 到 `120` 的十進位整數（去掉前後空白），其他一律回 30。
- [ ] **Step 5: `sh <scratchpad>/vmtest.sh backend` 全部通過。**
- [ ] **Step 6: Commit** `feat(api): instance start wait setting`（revert 是另一個 commit，用 git 預設訊息）

### Task 7: 情境程式：自己等容器 healthy，等不到也給連結

**Files:**
- Revert: commit `5a5c73d`
- Create: `infra/scenarios/internal/scenario/wait.go`、`infra/scenarios/internal/scenario/wait_test.go`
- Modify: `infra/scenarios/single/main.go`、`infra/scenarios/multi/main.go`、`infra/scenarios/single/main_test.go`、`infra/scenarios/multi/main_test.go`

**Interfaces:**
- Consumes：Task 6 寫的 `<NetworkDir>/wait-timeout`。
- Produces：

```go
// wait.go
const DefaultWait = 30 * time.Second
func ReadWait(dir string) time.Duration                 // 不存在、空白、不是 0..120 的整數 -> DefaultWait
type ContainerState struct {
    Running bool
    Health  string // "" 代表 image 沒有 HEALTHCHECK
}
type Inspector func(id string) (ContainerState, error)
type Target struct{ Name, ID string }
func WaitHealthy(targets []Target, limit, tick time.Duration, inspect Inspector) []string // 每個沒等到 healthy 的容器一行 "<Name>: <原因>"
func InspectDocker(id string) (ContainerState, error)  // Global Constraints 的 Docker 查詢
```

  兩個 `main.go` 各加 `var inspectContainer scenario.Inspector = scenario.InspectDocker` 與 `var pollInterval = time.Second`（測試可覆寫，和現有的 `networkDir` 一樣）。`InspectDocker` 用的 socket 路徑放在 `scenario` 套件的變數裡，測試可覆寫。

- [ ] **Step 1:** `git revert --no-edit 5a5c73d`，`sh <scratchpad>/vmtest.sh go` 全部通過。
- [ ] **Step 2: 寫測試**
  - `wait_test.go`：
    - `TestReadWait`：不存在→30s、`""`→30s、`"0"`→0、`"120"`→120s、`" 15\n"`→15s、`"121"`、`"-1"`、`"abc"`、`"1.5"`→30s。
    - `TestWaitHealthy` 的子測試（limit 用幾十毫秒、tick 用幾毫秒）：
      - 上限 0：inspect 從未被呼叫，回傳 nil。
      - `starting`、`starting`、`healthy`：回傳 nil，inspect 被呼叫 3 次。
      - 沒有 HEALTHCHECK（`Health == ""`）：立即結束，回傳 nil。
      - `unhealthy`：一行含 `unhealthy`。
      - `Running == false`：一行含 `stopped`。
      - inspect 回錯誤：一行含該錯誤訊息。
      - 一直 `starting`：一行含 `not healthy after`，總時間不超過 limit 加兩個 tick。
      - 兩個容器，一個沒有 HEALTHCHECK、一個先 `starting` 後 `healthy`：沒有 HEALTHCHECK 的只被查一次。
    - `TestInspectDocker`：在 `t.TempDir()` 開一個 unix socket 的 HTTP 伺服器，對 `/containers/<id>/json` 回 `{"State":{"Running":true,"Health":{"Status":"starting"}}}` 時得到 `{true, "starting"}`；沒有 `Health` 時得到 `Health == ""`；回 404 時得到錯誤。
  - `multi/main_test.go`：
    - `TestMultiWaitsForHealthy` 改寫：假 inspector 記錄被查的 id，db 先回 `starting` 再回 `healthy`，其他服務回沒有 HEALTHCHECK；連結照常產生，每個服務的容器 id 都被查過，所有容器的輸入都沒有 `wait` 與 `waitTimeout`。
    - `TestMultiNoWaitWhenZero`：`wait-timeout` 寫 `0`，inspector 從未被呼叫，連結照常產生。
    - `TestMultiLinkWhenNeverHealthy`：`wait-timeout` 寫 `1`、`pollInterval` 調小，db 一直 `starting`，連結照常產生。
  - `single/main_test.go`：`TestSingleWaitsForHealthy`：inspector 被以該容器的 id 呼叫，連結照常產生。
- [ ] **Step 3: `sh <scratchpad>/vmtest.sh go` 新測試失敗。**
- [ ] **Step 4: 實作**
  - `deploy` 開頭讀 `wait := scenario.ReadWait(networkDir)`。
  - 連結改由 `pulumi.All(<entry 的 Ports>, <每個容器的 ID()>...)` 產生：在 apply 裡組出 `[]scenario.Target`（multi 依 `cfg.Services` 的順序、名稱用服務名；single 名稱用 `container`），呼叫 `scenario.WaitHealthy(targets, wait, pollInterval, inspectContainer)`，每一行回傳值用 `req.Ctx.Log.Warn(note, nil)` 記錄，再照原本的方式產生連結。
  - 原因文字：`not healthy after <limit>`、`unhealthy`、`stopped before it was healthy`、`cannot check health: <err>`。
- [ ] **Step 5: `sh <scratchpad>/vmtest.sh go` 全部通過，gofmt 沒有輸出（`sh <scratchpad>/vm.sh 'docker run --rm -v ~/cs-sdd/infra/scenarios:/src -w /src golang:1.27-alpine gofmt -l .'`）。**
- [ ] **Step 6: Commit** `feat(scenarios): wait for healthy containers, then give the link anyway`

### Task 8: 設定頁的等候上限

**Files:**
- Create: `frontend/lib/startup.ts`、`frontend/lib/startup.test.ts`、`frontend/app/api/settings/instance-start/route.ts`（照 `frontend/app/api/settings/network/route.ts`）
- Modify: `frontend/app/settings/page.tsx`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes：Task 6 的 `GET/PUT /settings/instance-start`。
- Produces：`export function isWaitSeconds(text: string): boolean`（去掉前後空白後只有數字，值在 0 到 120）

- [ ] **Step 1: 寫測試**（`startup.test.ts`）：`"0"`、`"30"`、`"120"`、`" 45 "` 為 true；`""`、`"-1"`、`"121"`、`"1.5"`、`"abc"`、`"1e2"` 為 false。
- [ ] **Step 2: 實作**
  - 設定頁在「題目預設值」區塊之後加第三個區塊，寫法照前兩個區塊（各自的 loaded、busy、訊息狀態）。
  - 欄位 `id="wait-seconds"`、`inputMode="numeric"`；不合規則時顯示 `waitSecondsInvalid` 並停用儲存；PUT 送 `{ wait_seconds: Number(值.trim()) }`；成功顯示 `startupSaved`。
  - 文字（`settings` 之下，`invalid_wait_seconds` 放在既有 `invalid_listen` 所在的錯誤訊息區）：

| 鍵 | en | zh-TW |
|---|---|---|
| `startup` | Instance start | instance 啟動 |
| `waitSeconds` | Longest wait for healthy containers (seconds) | 等候容器 healthy 的上限（秒） |
| `waitSecondsHint` | Containers whose image has a HEALTHCHECK: the link appears as soon as they are healthy, or after this many seconds at the latest. 0 turns waiting off. Applies to instances started after saving. | image 有 HEALTHCHECK 的容器 healthy 之後就會給連結，最多等這麼多秒。0 代表不等候。存檔後啟動的 instance 立即套用。 |
| `waitSecondsInvalid` | Enter a whole number from 0 to 120. | 請輸入 0 到 120 的整數。 |
| `startupSaved` | Saved. Instances started from now on use it. | 已儲存，之後啟動的 instance 會使用這個設定。 |
| `invalid_wait_seconds` | The wait must be a whole number of seconds from 0 to 120. | 等候上限必須是 0 到 120 秒的整數。 |

- [ ] **Step 3: `sh <scratchpad>/vmtest.sh frontend` 以 `docker build rc=0` 結束。**
- [ ] **Step 4: Commit** `feat(web): instance start wait on the settings page`

### Task 9: 範本說明、smoke 與 e2e

**Files:**
- Modify: `backend/templates/nginx-php-db/template.yml`、`tests/templates-smoke.sh`、`tests/e2e/test_webapp.py`

- [ ] **Step 1:** `template.yml` 的 description 把 `; db is waited for until healthy` 改成 `; the instance link appears once db is healthy (up to the wait set on the settings page)`。
- [ ] **Step 2:** smoke：db 變成 healthy 之後，`tables` 只檢查一次（不用 `wait_for` 重試）。
- [ ] **Step 3:** e2e `test_multi_template_publish`：第一次發佈前用 `put_file` 加入 `shared/app/db.php`（內容如下，一字不差）；dave 的 `start_instance` 之後立刻 GET 一次 `<url>/db.php`（不重試），要是 200 而且以 `notes=` 開頭。

```php
<?php
$p = new PDO('mysql:host=db;dbname=app', 'root', getenv('DB_PASSWORD'));
echo 'notes=' . $p->query('SELECT COUNT(*) FROM notes')->fetchColumn();
```

- [ ] **Step 4:** `sh <scratchpad>/vmtest.sh smoke` 以 `ALL PASS` 結束；`python -m py_compile tests/e2e/test_webapp.py` 沒有錯誤（e2e 本身在 Task 11 由 controller 執行）。
- [ ] **Step 5: Commit** `test: the database is ready when the link appears`

### Task 10: 文件

**Files:**
- Modify: `docs/en/authoring.md`、`docs/zh-TW/authoring.md`、`docs/en/reference.md`、`docs/zh-TW/reference.md`、`docs/en/troubleshooting.md`、`docs/zh-TW/troubleshooting.md`

- [ ] **Step 1: authoring**（改寫 Task 4 加入的「Waiting for healthy containers」一節與相關文字，中英對齊）：
  - image 有 HEALTHCHECK 的容器，instance 會等它 healthy 才給連結，最多等設定頁的上限（預設 30 秒，0 不等候）。容器停止、被判定 unhealthy 或上限到了，就照樣給連結；instance 不會因此失敗。chall-manager v0.6.7 看不到 Pulumi 的警告，所以文件請出題者用 `docker inspect -f '{{json .State.Health}}' <container>` 查容器的健康記錄。單容器與多容器題目都適用。
  - 沒有 `--start-period` 時，第一次檢查要等一個 `--interval`（預設 30 秒），所以要像範本一樣設定 `--start-period` 與 `--start-interval`。base image 繼承的 HEALTHCHECK 也算，寫 `HEALTHCHECK NONE` 可以關掉。
  - 容器的啟動順序不保證，只有掛載別人資料夾的服務一定在來源之後啟動；啟動時就要連其他服務的程式要自己重試。
  - 既有的 `nginx-php-db` 題目，在 db 的 Dockerfile 加上 Global Constraints 那一行再重新發佈（附上那一行）。需要重建過的 scenario image（`install.sh` 會重建，清理頁也有重建按鈕）。
  - 「設定頁」一節補上「instance 啟動」區塊的說明。
  - 範本表格與 `nginx-php-db` 的說明，和新的行為一致。
- [ ] **Step 2: reference**：移除 Task 4 加入的 `wait` 列。
- [ ] **Step 3: troubleshooting**：加一項：連結出現了服務卻還沒準備好時，檢查該服務的 HEALTHCHECK（是否設定、`--start-period`）與設定頁的上限，並用 `docker inspect -f '{{json .State.Health}}' <container>` 看容器的健康記錄（chall-manager 看不到警告）；並連到 authoring 的等候一節。
- [ ] **Step 4: `python tests/docs-check.py` 輸出 `docs check: OK`；三個 zh-TW 檔案用 `python C:/Users/csf/.claude/skills/zh-tw-writing/scripts/check_zh.py` 檢查，改動的文字沒有新的用語、標點或 AI 腔提醒；`git show --stat HEAD` 列出六個檔案。**
- [ ] **Step 5: Commit** `docs: waiting for healthy containers, the settings page limit`

### Task 11: VM 驗收（controller）

- [ ] **Step 1:** VM 上原地執行 `sudo ./install.sh`：rc 0，沒有重新產生密碼，情境 image 重建。
- [ ] **Step 2:** 完整 e2e 全數通過、沒有殘留（含 Task 9 的 db.php 檢查，以及 instance 執行中重新發佈）；templates smoke `ALL PASS`。
- [ ] **Step 3:** `nginx-php-db` 題目，初始化 SQL 結尾加上 `DO SLEEP(15);` 並加入 db.php：拿到連結時 db.php 第一次就回 `notes=`，等候時間在 15 秒以上；記錄秒數。
- [ ] **Step 4:** db 的 HEALTHCHECK 一直失敗的題目：照樣拿到連結，記錄等了幾秒；用 `docker inspect` 確認該容器的健康狀態不是 healthy；除了執行中的 instance 之外沒有多出來的 `challenge-*` 容器。
- [ ] **Step 5:** 設定頁（API）把上限改成 0：新的 instance 不等候；改回 30，GET 回 30。
- [ ] **Step 6:** 清掉驗收用的題目、使用者與 instance，確認沒有殘留。
