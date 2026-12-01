# 重建 scenario 時即時顯示輸出 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 清理頁按下「重新建置」後立刻出現輸出視窗並每秒更新，和發布題目一樣；建置改在背景執行，不再受 300 秒轉送上限影響。

**Architecture:** `POST /scenarios/rebuild` 取得閘門後交給 FastAPI `BackgroundTasks` 執行，輸出存在 `scenario_service` 模組內的記憶體狀態（api 固定一個 worker），`GET /scenarios/rebuild` 回傳狀態與記錄；前端把發布頁的輪詢抽成共用 hook，清理頁用它輪詢重建狀態。

**Tech Stack:** FastAPI 0.165（`BackgroundTasks`）、SQLAlchemy、Next.js 16、next-intl、node --test。

**Spec:** `docs/superpowers/specs/2026-12-01-scenario-rebuild-live-log-design.md`

## Global Constraints

- 分層：routes → services → repositories／clients；模組以帶後綴的名稱匯入（`from app.services import scenario_service`），不用 `as`（`httpx2 as httpx` 是既有例外）。
- 重建狀態只有四種：`idle`、`running`、`succeeded`、`failed`；`GET /scenarios/rebuild` 回 `{"status": ..., "log": "<以 \n 結尾的多行文字>"}`。
- 閘門沿用 `cleanup_service.begin` / `end`：發布中回 409 `publish_running`，清理或重建中回 409 `cleanup_running`。
- 失敗時記錄的最後一行是 `FAILED: <例外訊息>`。
- `install.sh` 使用的 CLI（`python -u -m app.cli.scenarios` → `scenario_service.rebuild`）行為不變。
- 錯誤碼 `scenario_rebuild_failed` 從 `errors.py` docstring、前端 `WITH_CAUSE` 與兩個語系的 `errors` 移除。
- 前端文字一律走 next-intl，`en.json` 與 `zh-TW.json` 的鍵必須一致。
- 測試只用假帳密。commit 結尾加上實作者自己模型的 `Co-Authored-By`，LF，不 push。
- 後端測試 `sh backend/tests/run.sh`、前端 `docker build frontend`，都在 dev VM 上以 aps 執行（測試用臨時容器，不碰 challsmith stack）。

## Review Focus

- 重建失敗（Go 編譯錯、registry 連不上、未預期的例外）：狀態變 `failed`，原因在記錄裡，閘門釋放，可以馬上再按一次。
- 重建途中離開清理頁再回來：看到 `running` 和目前為止的輸出，並繼續更新。
- 重建進行中又按一次（雙擊或另一個分頁）：409 顯示「清理或重建進行中」，進行中的那次不受影響。
- api 在重建途中重啟：`GET` 回 `idle`，頁面停止輪詢，不會永遠顯示進行中。
- 輪詢失敗（api 暫時連不上）：重試至多 5 次後顯示錯誤；發布頁的輪詢行為與改動前相同。

---

### Task 1: 後端背景重建與狀態查詢

**Files:**
- Modify: `backend/app/services/scenario_service.py`
- Modify: `backend/app/api/deps.py`（新增 `get_registry_factory`）
- Modify: `backend/app/api/routes/scenarios.py`
- Modify: `backend/app/services/errors.py`（docstring 移除 `scenarios:` 那一行）
- Test: `backend/tests/test_scenarios.py`

**Interfaces:**
- Consumes: `cleanup_service.begin(db)`、`cleanup_service.end(db)`、`publish_service` 的 `BackgroundTasks` 寫法（`lambda: Session(get_engine())`）。
- Produces:
  - `scenario_service.start(db: Session) -> None`
  - `scenario_service.run(db_factory: Callable[[], Session], docker, registry_factory: Callable[[], RegistryClient]) -> None`
  - `scenario_service.current() -> dict`（`{"status": str, "log": str}` 的複本）
  - 模組狀態 `_state = {"status": "idle", "log": ""}`，以 `threading.Lock` 保護；函式每次都從模組全域讀 `_state`，測試才能用 monkeypatch 換掉。
  - `deps.get_registry_factory() -> Callable[[], registry_client.RegistryClient]`
  - HTTP：`POST /scenarios/rebuild` → 202 `current()`；`GET /scenarios/rebuild` → `current()`

- [ ] **Step 1: 改寫路由測試（先失敗）**

在 `test_scenarios.py`：
- autouse fixture 把 `scenario_service._state` monkeypatch 成 `{"status": "idle", "log": ""}`。
- `api` fixture 改為覆寫 `deps.get_registry_factory`（回傳一個產生 `FakeRegistry` 的函式，測試要能拿到那個實例），`FakeRegistry.close()` 記下 `closed = True`。
- 刪除三個 `test_route_turns_*_into_502`，改成下列測試（`GET` 指 `api.get("/scenarios/rebuild").json()`）：

```python
def test_status_is_idle_before_any_rebuild(api):
    assert api.get("/scenarios/rebuild").json() == {"status": "idle", "log": ""}

def test_routes(api):  # 取代原本的同名測試
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 202 and r.json() == {"status": "running", "log": ""}
    s = GET
    assert s["status"] == "succeeded" and "pushed challsmith/scenarios/single:v1" in s["log"]
    assert api.get("/scenarios").json() == {"single": None, "multi": None}

def test_build_failure_ends_the_run_failed(api, db):          # FakeDocker(fail_build=True)
    # POST 202；GET 的 status == "failed"，log 最後一行 == "FAILED: go: boom"；閘門已釋放
def test_registry_transport_error_ends_the_run_failed(api):   # push_artifact 丟 httpx.ConnectError("registry down")
    # status "failed"，"registry down" in log
def test_os_error_ends_the_run_failed(api):                   # build_output 丟 FileNotFoundError("out/single/main")
    # status "failed"，"out/single/main" in log
def test_unexpected_error_ends_the_run_failed(api, db):       # build_output 丟 RuntimeError("bug")
    # status "failed"，"FAILED: bug" in log，閘門已釋放
def test_gate_released_after_success(api, db):
    # POST 後 db.expire_all()，cleanup_service.cleanup_running(db) is False
def test_rebuild_refused_while_rebuilding(api, db):
    cleanup_service.begin(db)
    r = api.post("/scenarios/rebuild")
    assert r.status_code == 409 and r.json()["code"] == "cleanup_running"
def test_background_closes_its_registry_client(api):
    # POST 後，factory 產生的 FakeRegistry.closed is True
```

`test_rebuild_refused_while_publishing`、`test_publish_refused_while_rebuilding`、`test_startup_clears_a_stale_rebuild_mark` 與 service 層的 `rebuild()` 測試保留不變。

- [ ] **Step 2: 執行，確認新測試失敗**

Run: `sh backend/tests/run.sh tests/test_scenarios.py`
Expected: 新的路由測試 FAIL（POST 仍回 200 或 502、沒有 GET 路由）。

- [ ] **Step 3: 實作**

- `scenario_service`：把現有 `rebuild()` 裡「建置 → 推送 → 找 chall-manager → 清快取 → 重啟」抽成私有函式，`rebuild()`（CLI）與 `run()`（背景）共用。`run()` 用 `registry_factory()` 建立 client 並在 `finally` 關閉；捕捉 `Exception` 記 `FAILED: {e}`；結束時先以 `db_factory()` 開的 session 呼叫 `cleanup_service.end`，再設定最終狀態，即使 `end` 失敗也要把狀態設好（巢狀 `finally`）。在 `_state` 旁用一行註解說明為什麼記憶體狀態可行（單一 worker，重啟時閘門也會清掉）。
- `deps.get_registry_factory`：回傳 `lambda: registry_client.RegistryClient(get_settings().registry_url)`，docstring 說明它給比請求活得久的背景工作用。
- 路由：`POST` 加 `status_code=202`，參數 `tasks: BackgroundTasks`、`db`、`docker=Depends(deps.get_docker_ops)`、`registry_factory=Depends(deps.get_registry_factory)`；先 `start(db)`，再 `tasks.add_task(scenario_service.run, lambda: Session(get_engine()), docker, registry_factory)`，回傳 `current()`。新增 `GET /scenarios/rebuild`。移除 `BadGateway` 與錯誤捕捉。

- [ ] **Step 4: 執行，確認全部通過**

Run: `sh backend/tests/run.sh`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/scenario_service.py backend/app/api/deps.py backend/app/api/routes/scenarios.py backend/app/services/errors.py backend/tests/test_scenarios.py
git commit -m "feat(scenarios): rebuild in the background and report status and log"
```

---

### Task 2: 前端輸出視窗

**Files:**
- Create: `frontend/lib/use-polled-run.ts`
- Modify: `frontend/app/c/[slug]/publish/page.tsx`（改用 hook）
- Modify: `frontend/app/api/scenarios/rebuild/route.ts`（新增 `GET`）
- Modify: `frontend/app/cleanup/page.tsx`（Scenario 區塊）
- Modify: `frontend/lib/api.ts`（`WITH_CAUSE` 移除 `scenario_rebuild_failed`）
- Modify: `frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes: Task 1 的 `POST`（202，body 是 `{status, log}`）與 `GET /scenarios/rebuild`。
- Produces:

```ts
// Polls `path` every second while the run it holds is "running"; restarts when path or nonce changes.
// 4xx stops polling (it will not fix itself); other errors stop after 5 in a row.
export function usePolledRun<T extends { status: string }>(path: string | null, nonce?: number): {
  run: T | null;
  setRun: (run: T | null) => void;
  error: string;
};
```

- [ ] **Step 1: hook 與發布頁**

把發布頁的 `run` state 與輪詢 effect 原樣搬進 `usePolledRun`：路徑或 nonce 改變時把 `error` 清空、立即查一次（不清除 `run`）；成功時清空 `error`、更新 `run`，狀態為 `running` 才在 1 秒後再查；失敗時設定 `error`（用 `useErrorText`），4xx 或連續 5 次失敗就停止，否則 1 秒後重試；卸載或改變時停止計時並忽略晚到的結果。發布頁改成 `const { run, setRun, error: pollError } = usePolledRun<Run>(runId === null ? null : \`/publish-runs/${runId}\`)`，`start()` 裡原本的 `setRun(null)` 保留，顯示 `error || pollError`。其餘發布頁的行為與文字不變。

- [ ] **Step 2: BFF 路由與清理頁**

- `app/api/scenarios/rebuild/route.ts` 加 `GET`，寫法與 `app/api/scenarios/route.ts` 相同。
- 清理頁 Scenario 區塊（型別 `type RebuildRun = { status: "idle" | "running" | "succeeded" | "failed"; log: string }`）：
  - `const { run, setRun, error: pollError } = usePolledRun<RebuildRun>("/scenarios/rebuild", nonce)`，進入頁面時就會查一次，`running` 時自動接著輪詢。
  - 按下重新建置：清空錯誤、`posting = true`，`setRun(await api<RebuildRun>("/scenarios/rebuild", jsonInit("POST", {})))` 後 `setNonce(n => n + 1)`；失敗顯示 `errorText(e)`（409 會是翻譯過的 `publish_running`／`cleanup_running`）；最後 `posting = false`。
  - `busy = posting || run?.status === "running"`；按鈕文字固定 `t("rebuild")`，`disabled={busy}`。
  - 按鈕旁 `<strong>`：`running` → `t("rebuilding")`，`succeeded` → `t("rebuildSucceeded")`，`failed` → `t("rebuildFailed")`，`idle` 不顯示。
  - `run` 存在且不是 `idle` 時顯示 `<pre className="log">{run.log}</pre>`，記錄變動時捲到底（同發布頁的 ref 寫法）。
  - digest：進入頁面時讀一次；`run.status` 變成 `succeeded` 或 `failed` 時再讀一次。讀取失敗時顯示錯誤，兩個項目顯示 `—`，不再顯示「Loading…」。
  - 移除 `<details>`「建置記錄」與 `log` state。
- 翻譯（兩個語系都要）：`cleanup.rebuildSucceeded`（`Rebuilt`／`重建完成`）、`cleanup.rebuildFailed`（`Rebuild failed`／`重建失敗`）；刪除 `cleanup.rebuildLog` 與 `errors.scenario_rebuild_failed`。`cleanup.rebuilding` 保留（`Rebuilding…`／`建置中…`）。
- `lib/api.ts` 的 `WITH_CAUSE` 移除 `scenario_rebuild_failed`。

- [ ] **Step 3: 驗證**

Run: `docker build frontend`（在 dev VM 上，包含 typecheck、`node --test lib/ utils/` 與 next build）
Expected: build 成功，翻譯鍵一致的測試通過。

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/use-polled-run.ts "frontend/app/c/[slug]/publish/page.tsx" frontend/app/api/scenarios/rebuild/route.ts frontend/app/cleanup/page.tsx frontend/lib/api.ts frontend/messages/en.json frontend/messages/zh-TW.json
git commit -m "feat(web): live scenario rebuild log on the cleanup page"
```
