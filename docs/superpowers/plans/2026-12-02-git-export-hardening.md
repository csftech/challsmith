# Git 匯出與請求大小的資安修正 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Git 匯出不再使用工作目錄（修掉 symlink 寫檔與 `.git` 指令執行），JSON 路由有請求大小上限，大型回應前釋放資料庫連線。

**Architecture:** `git_client.GitRepo._commit_and_push` 以暫時 index 或 fast-import 從遠端 tree 建立新 commit 並推送，跳過 git 無法儲存的路徑並回報；`sync_service.git_export` 依實際匯出的內容計算 `sync_hash`；API 加一個 ASGI body-size middleware；前端顯示跳過清單並降低 Next proxy 緩衝上限。

**Tech Stack:** Python 3 / FastAPI 0.165 / SQLAlchemy 2.1、git 2.54（API 容器內）、Next.js 16、next-intl。

**Spec:** `docs/superpowers/specs/2026-12-02-git-export-hardening-design.md`

## Global Constraints

- 匯出時不得 checkout、clean、在工作目錄寫檔，也不得執行 `git add`、`git status`、`git commit`；只能用不碰工作目錄的底層指令。
- 跳過的路徑：任何一段是 `.git`（不分大小寫）、會形成檔案／資料夾同名的、含控制字元（U+0000–U+001F、U+007F）的；結果欄位 `skipped` 為排序過的 `<slug>/<path>` 清單。
- 有跳過檔案的題目，`sync_hash` 用實際匯出的檔案計算；其他題目維持現在的計算方式。
- JSON body 上限 1 MiB，回 413 `{"detail": "request body too large", "code": "body_too_large"}`；三條大檔案路由不套用。
- `experimental.proxyClientMaxBodySize: "1mb"`。
- 分層：routes → services → repositories／clients；模組以帶後綴的名稱匯入，不用 `as`。前端文字走 next-intl，兩個語系鍵一致。
- 測試只用假帳密。commit 結尾加上實作者自己模型的 `Co-Authored-By`，LF，不 push。
- 後端測試 `sh backend/tests/run.sh`、前端 `docker build frontend`，都在 dev VM 上以 aps 執行。

## Review Focus

- 遠端分支不存在（第一次匯出）：從空樹建立 commit，推送成功（Task 1）。
- 匯出後內容沒有變化：不建立 commit，回 `commit: null`（Task 1，沿用既有測試）。
- 改名後匯出：舊資料夾從 Git 移除，新資料夾寫入（Task 1，沿用既有測試）。
- 被跳過檔案的題目之後從 Git 匯入，不會刪除被跳過的檔案（Task 1）。
- 正常大小的 JSON 請求（例如題目設定、同步套用）不受 1 MiB 上限影響（Task 2）。

---

### Task 1: Git 匯出改用底層指令並回報跳過的路徑

**Files:**
- Modify: `backend/app/clients/git_client.py`（`_commit_and_push`）、`backend/app/services/sync_service.py`（`git_export`）
- Modify: `frontend/app/sync/page.tsx`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`、`README.md`、`README_ZH-TW.md`（Git 同步段落補一句：路徑含 `.git` 等 git 無法儲存的檔案不會進 Git，仍保留在備份檔）
- Test: `backend/tests/test_sync.py`（或新的 `backend/tests/test_git_export.py`）

**Interfaces:**
- Produces: `commit_and_push(...)` 的結果多一個 `"skipped": list[str]`（錯誤時為 `[]`）；`git_export` 的回應包含它；前端 `Exported` 型別加 `skipped: string[]`。

- [ ] **Step 1: 寫測試**（沿用 `test_sync.py` 既有的本機 bare repo／`file://` 遠端寫法）

```python
def test_export_skips_embedded_git_without_running_it(api, db, tmp_path):
    # 題目檔案含 shared/.git/{HEAD, config, refs/heads/main, objects/...}：用 git 在 tmp 建一個真正有 commit 的 repo，
    # 把它的 .git 目錄每個檔案原樣存進 shared/.git/...，config 設 core.fsmonitor = "touch <tmp_path>/proof"
    # 匯出（push=True）：成功；<tmp_path>/proof 不存在；遠端 tree 沒有任何 .git 路徑；skipped 列出那些路徑
def test_export_ignores_remote_symlink(api, db, tmp_path):
    # 遠端分支先放一個 commit，其中 <dir>/<slug> 是指向 tmp_path/outside 的 symlink（outside 內放一個檔案）
    # 匯出該題目：成功；outside 裡的檔案沒變，也沒有新檔案；遠端 tree 裡 <dir>/<slug> 是一般資料夾，含題目檔案
def test_export_skips_legacy_clash_and_control_chars(api, db, tmp_path):
    # 直接寫入 shared/a 與 shared/a/b、以及含 "\r" 的路徑（繞過驗證）；匯出成功，這些被跳過，其他檔案都在
def test_skipped_files_survive_git_import(api, db, tmp_path):
    # 上一題匯出後做 Git 預覽：該題分類為 db_changed；套用後被跳過的檔案仍在資料庫
def test_export_first_push_to_empty_remote(api, db, tmp_path):
    # 遠端沒有分支：從空樹建立 commit 並推送成功（若既有測試已涵蓋就沿用）
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_sync.py`
Expected: 新測試 FAIL（`.git` 那題的 proof 檔案會被建立，或匯出失敗）。

- [ ] **Step 3: 實作**

- `_commit_and_push`：`fetch()` 後取得 `refs/remotes/origin/<branch>`；用 `GIT_INDEX_FILE` 指向 `self.home` 下的暫時 index（`_run` 需要能帶額外環境變數），`read-tree` 遠端 commit 或 `--empty`，`rm --cached -r -q --ignore-unmatch` 移除 `remove ∪ folders` 的資料夾，`hash-object -w --stdin` 寫 blob 後 `update-index --index-info`（`-z`）加入，`write-tree` 比對遠端 tree，相同就回沒有變更；不同就 `-c commit.gpgsign=false commit-tree <tree> [-p <parent>] -m <message>`，`update-ref refs/heads/<branch>`，再 push `<commit>:refs/heads/<branch>`。也可以改用 `git fast-import` 一次寫完，條件相同。
- 跳過的判斷在寫入前完成（`challenge_schema.path_clashes` 可重用）。
- `git_export`：有跳過檔案的題目用剩下的檔案算 `sync_hash`（`_hash_of_folder` 的輸入扣掉被跳過的檔案）。
- 前端同步頁：`skipped` 非空時顯示提示與清單；新增翻譯鍵。

- [ ] **Step 4: 跑測試確認通過**

Run: `sh backend/tests/run.sh` 與 `docker build frontend`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend frontend README.md README_ZH-TW.md
git commit -m "fix(sync): build git exports with plumbing and skip paths git cannot store"
```

### Task 2: JSON 請求大小上限與釋放資料庫連線

**Files:**
- Create: `backend/app/core/body_limit.py`（ASGI middleware）
- Modify: `backend/app/main.py`（掛上 middleware）、`backend/app/api/routes/challenges.py`（`get_file`、`files-archive`）、`backend/app/api/routes/sync.py`（`backup`、`archive_preview`）、`frontend/next.config.ts`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`（`errors.body_too_large`）
- Test: `backend/tests/test_body_limit.py`

**Interfaces:**
- Produces: `body_limit.BodyLimit(app, max_bytes: int, exempt: re.Pattern)`。

- [ ] **Step 1: 寫測試**

```python
def test_json_over_limit_is_413_before_auth(client):    # 未登入、Content-Length 1 MiB+1 的 JSON → 413 body_too_large（不是 401）
def test_json_within_limit_passes(api):                 # 正常的題目設定 PUT 仍成功
def test_chunked_over_limit_is_413(client):             # 沒有 Content-Length、分塊送超過 1 MiB → 413
def test_large_body_routes_are_exempt(api):             # 2 MiB 的檔案 PUT 與 zip 上傳照常處理（不被 413）
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_body_limit.py`
Expected: FAIL。

- [ ] **Step 3: 實作**

- middleware 只處理 http 請求；路徑符合 `^/challenges/[^/]+/(upload|files/.+)$` 或 `^/sync/archive/preview$` 時直接放行；`Content-Length` 超過就回 413；否則包住 `receive` 計數，超過時回 413（尚未送出回應時）並停止讀取。
- 四個大型回應路由在組好回應內容後、回傳前 `db.rollback()`，附一行註解。
- `next.config.ts` 加 `experimental: { proxyClientMaxBodySize: "1mb" }`；翻譯 `errors.body_too_large`。

- [ ] **Step 4: 跑測試確認通過**

Run: `sh backend/tests/run.sh` 與 `docker build frontend`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend frontend
git commit -m "fix(api): cap JSON request bodies and release the DB before large responses"
```

### Task 3: 驗收（由 controller 執行）

- [ ] 整體審查與修正後，用最強模型、最高 effort 做資安檢測。
- [ ] VM：原地升級安裝 rc 0、沒有重新產生密碼；e2e 全數通過；設定一個 VM 上的本機 bare repo 為 Git 遠端，透過網頁後端實際匯出一題含 `shared/.git/` 內嵌 repo（fsmonitor 指向建立標記檔）的題目，確認標記檔不存在、匯出成功、`skipped` 有列出；再做一次 Git 預覽與套用確認檔案仍在；最後把 Git 設定還原。
