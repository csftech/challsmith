# 容器 healthy 之後才給連結 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 多容器題目裡，image 有 HEALTHCHECK 的容器 healthy 之後 instance 才算建好，CTFd 才拿到連結；`nginx-php-db` 的 db 預設帶 HEALTHCHECK。

**Architecture:** 發佈時後端檢查每個服務 image 的 HEALTHCHECK，有的服務在送給 multi 情境的設定帶 `"wait": true`。Go 情境程式對這些容器設定 Pulumi docker 的 `Wait` 與固定的 `WaitTimeout`，連結在所有資源建立後才產生。範本的 db Dockerfile 用 MariaDB 內建的 `healthcheck.sh`。

**Tech Stack:** Python 3／FastAPI、Go 1.27／pulumi-docker v5.3.0、Docker HEALTHCHECK、pytest、shell（templates-smoke）。

**Spec:** `docs/superpowers/specs/2026-12-08-wait-healthy-design.md`

## Global Constraints

- 只有 HEALTHCHECK 存在、而且 `Test` 不是 `["NONE"]` 也不是空的 image 才算有 healthcheck。
- 送給 multi 情境的服務設定：有 healthcheck 時帶 `"wait": true`，沒有時不帶 `wait` 鍵。single 情境的設定不帶 `wait`。`wait` 不影響 `content_hash`。
- Go：`Service.Wait bool`，JSON `wait,omitempty`；`Wait` 為 true 的容器設定 `Wait: true` 與 `WaitTimeout: 180`（秒，常數 `waitTimeout`）。180 秒比 CTFd 外掛呼叫 chall-manager 的逾時（預設 600 秒）短，留時間給 image 下載與其他容器。
- 不調整容器的啟動順序；沒有 HEALTHCHECK 的題目行為不變。
- 範本 db 的 HEALTHCHECK 一字不差：`HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["healthcheck.sh", "--connect", "--innodb_initialized"]`
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式；註解只寫程式看不出的原因。分層為 routes → services → repositories，模組以帶後綴的名稱匯入，不用 `as`。
- 文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`；zh-TW 用台灣用語與專案用詞（「發佈」「instance」「出題者」「scenario」）。公開 repo 不能出現 VM 的真實 IP 或帳密；測試只用假資料。
- commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`（`<scratchpad>` 由 controller 提供完整路徑），只有 controller 執行 install.sh。

## Review Focus

- 直接使用現成 image、而且 image 已在本機 registry 的服務（`mirror_ref` 原樣傳回，不會先拉）：檢查前要先拉下來，不能因為本機沒有而發佈失敗（Task 1 的測試）。
- 子 image 用 `HEALTHCHECK NONE` 關掉繼承來的檢查：不帶 `wait`，否則 Pulumi 會出錯（Task 1 的測試）。
- single 情境的題目 image 有 HEALTHCHECK：設定不帶 `wait`，發佈與開 instance 照常（Task 1 的測試）。
- HEALTHCHECK 一直失敗：instance 在逾時後失敗，CTFd 顯示錯誤，不留下容器（Task 5 的 VM 驗收）。
- 已在跑的 instance 遇到重新發佈：被重建的 db 容器一樣等 healthy，更新不會因此失敗（Task 5 的 e2e：`test_multi_template_publish` 會在 instance 執行中重新發佈）。

---

### Task 1: 發佈時偵測 HEALTHCHECK

**Files:**
- Modify: `backend/app/clients/docker_client.py`（`healthcheck_enabled`、`DockerOps.has_healthcheck`）、`backend/app/services/publish_service.py`（`run_publish` 收集、`build_additional` 輸出）
- Test: `backend/tests/test_publish.py`（`FakeDocker` 加 `has_healthcheck`）、`backend/tests/test_docker_client.py`（已存在，加在裡面）

**Interfaces:**
- Produces：

```python
# docker_client.py
def healthcheck_enabled(config_json: str) -> bool        # docker inspect 的 {{json .Config.Healthcheck}} 輸出
class DockerOps:
    def has_healthcheck(self, image: str, log: Log) -> bool   # image 必須已在本機

# publish_service.py
def build_additional(meta, images: dict[str, str], waits: frozenset[str] = frozenset()) -> tuple[str, dict[str, str]]
```

- [ ] **Step 1: 寫測試**

```python
# test_docker_client.py
@pytest.mark.parametrize("raw, expected", [
    ("null", False), ('{"Test":["NONE"]}', False), ('{"Test":[]}', False),
    ('{"Test":["CMD","healthcheck.sh","--connect"],"Interval":30000000000}', True),
    ('{"Test":["CMD-SHELL","curl -f localhost"]}', True),
])
def test_healthcheck_enabled(raw, expected):
    assert docker_client.healthcheck_enabled(raw) is expected
```

`test_publish.py`：`FakeDocker` 加 `healthchecks: set[str]`（建構參數，預設空）與 `has_healthcheck(image, log)`，記錄 `("inspect", image)`，`image` 含有集合裡任一字串時回傳 True（例如集合放 `"-db:"` 就代表 db 的 build tag 有 healthcheck）。新增：
- `test_build_additional_wait`：multi 題目，`waits={"db"}` → `svcs["db"]["wait"] is True`，`"wait" not in svcs["web"]`、`"wait" not in svcs["php"]`；不傳 `waits` 時沒有任何服務帶 `wait`。
- `test_build_additional_single_ignores_wait`：single 題目傳 `waits={"app"}`（服務名照該測試題目）→ `add` 沒有 `wait`。
- `test_publish_marks_healthchecked_services`：用 `nginx-php-db` 建題，`FakeDocker` 讓 db 的 build tag 有 healthcheck，發佈後 CTFd payload 的 `additional["services"]` 裡只有 db 帶 `"wait": true`。
- `test_publish_checks_image_services`：multi 題目加一個 `image: "nginx:1.30-alpine"` 的服務（會被鏡像）與一個 `image: f"{PREFIX}/x:1"` 的服務（本機 registry，原樣使用）；兩者都被 `has_healthcheck` 檢查，後者在檢查前有 `("pull", f"{PREFIX}/x:1")`。
- `test_publish_single_skips_inspect`：single 題目發佈時不呼叫 `has_healthcheck`。

- [ ] **Step 2: `sh <scratchpad>/vmtest.sh backend -k "healthcheck or wait or image_services or skips_inspect"` 新測試失敗。**

- [ ] **Step 3: 實作**
  - `healthcheck_enabled`：解析 JSON，`None`、空的 `Test`、`Test[0] == "NONE"` 為 False。
  - `has_healthcheck`：`docker image inspect --format '{{json .Config.Healthcheck}}' -- <image>`（`quiet=True`），交給 `healthcheck_enabled`。檢查失敗時讓 `DockerError` 照常往上拋，發佈失敗並留下 log。
  - `run_publish`：只有 `meta.scenario == "multi"` 時檢查。建好的服務檢查剛 build 的 tag；鏡像的服務檢查鏡像後的 `dst`；`dst == svc.image`（已在本機 registry）時先 `docker.pull(dst)` 再檢查。有 healthcheck 的服務名收進 `waits`，傳給 `build_additional`。
  - `build_additional`：multi 的服務 `d` 在 `svc.name in waits` 時加 `d["wait"] = True`。

- [ ] **Step 4: `sh <scratchpad>/vmtest.sh backend` 全部通過。**

- [ ] **Step 5: Commit** `feat(api): mark services whose image has a HEALTHCHECK`

### Task 2: 情境程式等容器 healthy

**Files:**
- Modify: `infra/scenarios/internal/scenario/config.go`（`Service.Wait`）、`infra/scenarios/multi/main.go`（常數 `waitTimeout = 180`、容器設定）
- Test: `infra/scenarios/internal/scenario/config_test.go`、`infra/scenarios/multi/main_test.go`

**Interfaces:**
- Consumes：Task 1 送出的 `"wait": true`（只在有 healthcheck 時出現）。
- Produces：`Service.Wait bool \`json:"wait,omitempty"\``

- [ ] **Step 1: 寫測試**
  - `config_test.go`：`TestParseMultiWait`，db 帶 `"wait":true` 時 `c.Services[i].Wait` 為 true，其他服務為 false。
  - `main_test.go`：`TestMultiWaitsForHealthy`，服務為 web（entry）、php、db（`"wait":true`）。db 容器的輸入 `wait` 為 true、`waitTimeout` 為 180；web 與 php 的輸入沒有 `wait` 也沒有 `waitTimeout`。另外確認沒有 `wait` 的既有測試情境（例如 `TestMultiNoMountNoVolume` 的服務）所有容器都沒有這兩個鍵。

- [ ] **Step 2: `sh <scratchpad>/vmtest.sh go` 新測試失敗。**

- [ ] **Step 3: 實作**：`if s.Wait` 時設定 `args.Wait = pulumi.Bool(true)` 與 `args.WaitTimeout = pulumi.Int(waitTimeout)`；常數旁註解一行說明為何是 180（比 CTFd 外掛的 600 秒逾時短）。

- [ ] **Step 4: `sh <scratchpad>/vmtest.sh go` 全部通過，gofmt 沒有輸出（`sh <scratchpad>/vm.sh 'docker run --rm -v ~/cs-sdd/infra/scenarios:/src -w /src golang:1.27-alpine gofmt -l .'`）。**

- [ ] **Step 5: Commit** `feat(scenarios): wait for healthy containers`

### Task 3: 範本 db 的 HEALTHCHECK

**Files:**
- Modify: `backend/templates/nginx-php-db/db/Dockerfile`、`backend/templates/nginx-php-db/template.yml`（`description` 補一句 db 會等 healthy）、`tests/templates-smoke.sh`（nginx-php-db 區段）
- Test: `tests/templates-smoke.sh`

- [ ] **Step 1: smoke 測試**：db 容器啟動後，`wait_for 180` 直到 `docker inspect -f '{{.State.Health.Status}}'` 為 `healthy`，成功時 `ok "nginx-php-db db becomes healthy"`，失敗時 `bad` 並印出 db 最後 5 行 log。放在 db `run` 之後、`db has notes` 之前。
- [ ] **Step 2: Dockerfile**：在 `COPY shared/db/ ...` 之後加上 Global Constraints 裡的那一行 HEALTHCHECK。
- [ ] **Step 3: `sh <scratchpad>/vmtest.sh smoke` 以 `ALL PASS` 結束，含 `PASS nginx-php-db db becomes healthy`。**
- [ ] **Step 4: Commit** `feat(templates): nginx-php-db db reports healthy after init`

### Task 4: 文件

**Files:**
- Modify: `docs/en/authoring.md`、`docs/zh-TW/authoring.md`、`docs/en/reference.md`、`docs/zh-TW/reference.md`

- [ ] **Step 1: authoring**（中英對齊，放在說明多容器題目的地方，位置由實作決定）：
  - 有 HEALTHCHECK 的服務會等 healthy 才給連結，啟動會多花這段時間；等候上限 180 秒，逾時或 unhealthy 時 instance 啟動失敗。
  - 容器的啟動順序不保證；啟動時就要連其他服務的程式要自己重試。
  - `nginx-php-db` 的 db 預設帶 HEALTHCHECK；既有題目在 db 的 Dockerfile 加上同一行即可（附上那一行）。
  - 要重建過的 scenario image 才會等候；`install.sh` 會重建，清理頁也有重建按鈕。
  - 範本表格裡 `nginx-php-db` 的說明同步更新。
- [ ] **Step 2: reference**：情境 `services` 設定的表格加一列 `wait`：可省略，`true` 時等這個容器 healthy（image 必須有 HEALTHCHECK，否則 instance 會失敗），發佈時由 image 自動決定。
- [ ] **Step 3: `python tests/docs-check.py` 輸出 `docs check: OK`；zh-TW 兩個檔案用 `python C:/Users/csf/.claude/skills/zh-tw-writing/scripts/check_zh.py` 檢查，改動的文字沒有新的用語、標點或 AI 腔提醒。**
- [ ] **Step 4: Commit** `docs: waiting for healthy containers`

### Task 5: VM 驗收（controller）

- [ ] **Step 1:** VM 上原地執行 `sudo ./install.sh`：rc 0，沒有重新產生密碼，情境 image 重建。
- [ ] **Step 2:** 完整 e2e 全數通過，沒有殘留（`test_multi_template_publish` 會在 instance 執行中重新發佈 `nginx-php-db`）。
- [ ] **Step 3:** 從 `nginx-php-db` 建題並發佈，CTFd 的 `additional` 裡只有 db 帶 `"wait": true`。開 instance：拿到連結的當下 db 的 health 為 `healthy`，首頁回應正常；記錄從按下啟動到拿到連結的秒數。
- [ ] **Step 4:** 另一題把 db 的 HEALTHCHECK 改成一直失敗（例如 `HEALTHCHECK --interval=1s --retries=1 CMD false`）：instance 在逾時內啟動失敗，CTFd 顯示錯誤；記錄失敗後是否留下 `challenge-*` 容器或 volume。
- [ ] **Step 5:** 從 `php` 範本建題（沒有 HEALTHCHECK）照常啟動（e2e 已涵蓋時記下即可）。
- [ ] **Step 6:** 清掉驗收用的題目、使用者與 instance，確認沒有殘留。
