# 題目 slug 改名 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 出題後可以在編輯頁修改 slug，改名或刪除的題目，下次 Git 匯出時刪除舊資料夾。

**Architecture:** `PUT /challenges/{slug}` 的 meta 帶不同 slug 即為改名，由 `challenge_service.update_meta` 處理；改名與刪除把舊 slug 記進一筆 setting，`sync_service.git_export` 交給 `GitRepo.commit_and_push` 刪除，Git 預覽把這些 slug 標成 `deleted_here`。前端編輯頁加 slug 欄位，改名後跳到新網址。

**Tech Stack:** FastAPI、SQLAlchemy、pytest（後端）；Next.js 16、next-intl（前端）；pytest + requests（e2e）。

**Spec:** `docs/superpowers/specs/2026-11-30-slug-rename-design.md`

## Global Constraints

- 分層：routes → services → repositories／clients，模組以 `from app.services import challenge_service` 這種帶後綴的名稱匯入，不用 `as`。
- 錯誤碼沿用既有的：名稱已存在 `Conflict(..., code="slug_exists")`（409）、保留字 `BadRequest(..., code="slug_reserved")`、發布中 `Conflict(..., code="publish_running")`。`slug_immutable` 移除（前後端都是）。
  - Ruling：spec 寫 `slug_taken`，這裡沿用意思相同、前端已有訊息的 `slug_exists`。
- 待刪除清單是 setting `git_pending_deletions`，值為 `{"slugs": [...]}`（排序、不重複），讀改寫都在 advisory lock `GIT_REMOVALS_LOCK = 0x676974` 內。
- `deleted_here` 只用於 Git 預覽（`kind == "git"`），備份檔預覽不套用。
- 清空清單的條件與更新 `sync_hash` 相同：`result["error"] is None and (result["pushed"] or result["commit"] is None)`。
- 測試只用假帳密。commit 結尾 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`，LF，不 push。
- 後端測試在 dev VM 跑：`sh backend/tests/run.sh`；前端以 `docker build frontend`（會跑 typecheck、test、build）驗證。

## Review Focus

- 改名 A→B 再改回 A（匯出前）：清單有 A、B，匯出要寫入 A、刪除 B，A 不能被刪。
- 同一次存檔同時改 slug 與 category：排序要用舊 slug 計算再改名，兩者都要生效。
- 清單裡的 slug 從沒匯出到 Git（例如建立後馬上刪除）：匯出不能失敗，沒有變更時也要清空清單。
- `push=False` 的匯出產生 commit 但沒 push：清單要保留。
- 發布進行中改名：回 409 `publish_running`，資料不變。

---

### Task 1: 後端改名與待刪除清單

**Files:**
- Modify: `backend/app/services/challenge_service.py`（`update_meta`、`delete_challenge`，新增清單函式）
- Test: `backend/tests/test_challenges.py`

**Interfaces:**
- Produces（Task 2 使用）：
  - `challenge_service.mark_git_removal(db: Session, slug: str) -> None`：在 lock 內把 slug 加入清單，不 commit。
  - `challenge_service.pending_git_removals(db: Session) -> list[str]`
  - `challenge_service.clear_git_removals(db: Session, slugs: list[str]) -> None`：在 lock 內從清單移除這些 slug（清單空了就刪掉 setting），不 commit。

- [ ] **Step 1: 改寫與新增測試**（`test_challenges.py`，沿用檔案裡的 `api`、`db` fixture；第 105 行原本斷言改 slug 回 400，改成下面的改名測試）

```python
def test_rename_moves_everything(api, db):
    # 建立 c1，設定 ctfd_id=7 與 sync_hash="h" 後，PUT meta 帶 slug "c2"
    # 斷言：200；GET /challenges/c1 為 404；GET /challenges/c2 的檔案清單與改名前相同；
    # 該筆資料 ctfd_id == 7、sync_hash == "h"；pending_git_removals(db) == ["c1"]

def test_rename_to_existing_is_409(api):        # c1、c2 都存在，c1 改成 c2 → 409，code "slug_exists"
def test_rename_to_reserved_is_400(api):        # 改成 RESERVED_SLUGS 裡的一個 → 400，code "slug_reserved"
def test_rename_during_publish_is_409(api, db): # 先 publish_service.start_run(db, "c1")，再改名 → 409 "publish_running"，c1 仍存在
def test_rename_with_category_change(api, db):  # 同一次 PUT 改 slug 與 category → c2 存在、category 已改、position 在新分類最後
def test_delete_marks_git_removal(api, db):     # 刪除 c1 → pending_git_removals(db) == ["c1"]
def test_git_removals_are_unique_and_clearable(db):
    # mark c1、c1、c2 → ["c1", "c2"]；clear(["c1"]) → ["c2"]；clear(["c2"]) → [] 且 setting 已刪除
```

- [ ] **Step 2: 在 VM 跑 `sh backend/tests/run.sh`，確認新測試失敗**（`slug_immutable` 的 400、清單函式不存在）。

- [ ] **Step 3: 實作**
  - `update_meta`：改用 `challenge_repository.get_by_slug_for_update` 取得資料列（與 `start_run` 的 row lock 互斥），slug 不同時依序檢查保留字、`publish_run_repository.get_running(db, ch)`、`slug_exists`。category 的排序處理維持用舊 slug，之後才設定 `ch.slug = meta.slug` 並 `mark_git_removal(db, slug)`。commit 時的 `IntegrityError`（同時改成同一個名稱）要 rollback 並轉成 `Conflict(code="slug_exists")`，做法同 `create_challenge`。
  - `delete_challenge`：在 `challenge_repository.delete_challenge` 之後、`db.commit()` 之前呼叫 `mark_git_removal(db, ch.slug)`。
  - 三個清單函式用 `setting_repository.get/put/delete` 與 `lock_key(db, GIT_REMOVALS_LOCK)`。

- [ ] **Step 4: 在 VM 跑 `sh backend/tests/run.sh`，全部通過。**

- [ ] **Step 5: Commit**：`feat(challenges): rename a challenge's slug`

### Task 2: Git 匯出刪除舊資料夾，預覽標示 `deleted_here`

**Files:**
- Modify: `backend/app/clients/git_client.py`（`commit_and_push`、`_commit_and_push`）
- Modify: `backend/app/services/sync_service.py`（`git_export`、`preview`）
- Test: `backend/tests/test_gitrepo.py`、`backend/tests/test_sync.py`

**Interfaces:**
- Consumes：Task 1 的 `pending_git_removals`、`clear_git_removals`。
- Produces：`GitRepo.commit_and_push(folders, message, push, remove: list[str] = ()) -> dict`，在寫入 `folders` 之前，對 `remove` 中不在 `folders` 裡的 slug 執行 `shutil.rmtree(root / slug, ignore_errors=True)`；之後的 `git add -A -- <dir>` 會一併記錄刪除。

- [ ] **Step 1: 寫測試**

```python
# test_gitrepo.py（沿用 remote fixture）
def test_export_removes_listed_folders(tmp_path, remote):
    # 先匯出 {"a": ..., "b": ...}；再 commit_and_push({"a": ...}, "m", True, remove=["b", "never-there"])
    # 斷言：remote 的 dir 底下只剩 a，沒有錯誤
def test_export_keeps_listed_folder_still_in_folders(tmp_path, remote):
    # remove=["a"] 而 folders 也有 "a" → a 仍在，內容是新的

# test_sync.py（沿用 make、configure、bare、edit）
def test_rename_then_export_removes_old_folder(api, db, tmp_path):
    # make c1、匯出、改名成 c2、匯出 → remote 只剩 c2；pending 為空；預覽只有 c2 且 "unchanged"
def test_delete_then_export_removes_folder(api, db, tmp_path):
def test_rename_back_before_export_keeps_folder(api, db, tmp_path):   # c1→c2→c1 後匯出：remote 只有 c1
def test_never_exported_removal_is_cleared(api, db, tmp_path):        # make c9 後刪除，匯出（無變更或有其他題目）→ 成功，pending 為空
def test_export_without_push_keeps_removals(api, db, tmp_path):       # push=False → pending 不變
def test_export_push_failure_keeps_removals(api, db, tmp_path):       # remote 不存在 → pending 不變
def test_preview_marks_deleted_here_and_apply_skips(api, db, tmp_path):
    # make c1、匯出、改名 c2（不匯出）→ Git 預覽：c1 為 "deleted_here"；apply 後 c1 不存在、applied 不含 c1
def test_archive_preview_ignores_removals(api, db):                   # 同上情境用備份檔預覽 → c1 為 "new"
```

- [ ] **Step 2: 在 VM 跑測試，確認失敗。**

- [ ] **Step 3: 實作**
  - `git_export`：讀 `removals = challenge_service.pending_git_removals(db)`，傳給 `commit_and_push(..., remove=removals)`；成功條件成立時，與 `sync_hash` 一起 `clear_git_removals(db, removals)` 再 commit。
  - `preview`：`kind == "git"` 時先讀清單一次；某個 slug 在清單中且資料庫沒有這個 slug 時，items 加 `{"slug", "status": "deleted_here"}`，stored 存 `{"status": "deleted_here", "db_hash": None}`。`apply` 不用改：第一個迴圈會比對 `db_hash`（期間有人用這個 slug 建題目就回 `changed_since_preview`），第二個迴圈會略過非 `new`／`source_changed`／`unchanged`／`keep_db` 的狀態。

- [ ] **Step 4: 在 VM 跑 `sh backend/tests/run.sh`，全部通過。**

- [ ] **Step 5: Commit**：`feat(sync): drop renamed and deleted challenges from the Git export`

### Task 3: 編輯頁 slug 欄位、文件與 e2e

**Files:**
- Modify: `frontend/app/c/[slug]/page.tsx`
- Modify: `frontend/app/sync/page.tsx`（`STATUS` 加 `deleted_here`）
- Modify: `frontend/messages/en.json`、`frontend/messages/zh-TW.json`
- Modify: `README.md`、`README_ZH-TW.md`
- Test: `tests/e2e/test_webapp.py`

- [ ] **Step 1: e2e 測試** `test_rename_then_republish`（沿用 `published`、`new_challenge`、`check`）：

```python
def test_rename_then_republish(web, admin, new_challenge):
    old = new_challenge("php")
    first = published(web, admin, old)            # CTFd 題目名稱是建立時的 old
    new = old + "-r"
    meta = check(web.get(f"{WEB}/api/challenges/{old}"))["meta"]
    try:
        check(web.put(f"{WEB}/api/challenges/{old}", json={**meta, "slug": new}))
        assert web.get(f"{WEB}/api/challenges/{old}").status_code == 404
        assert check(web.get(f"{WEB}/api/challenges/{new}"))["status"]["publish"] == "modified"
        status, log = publish(web, new)
        assert status == "succeeded", log
        second = ctfd_challenge(admin, old)       # 名稱沒改，所以仍用 old 查
        assert second["id"] == first["id"]
        assert f"/{new}-app:" in second["additional"]["image"]
    finally:
        web.delete(f"{WEB}/api/challenges/{new}", timeout=INSTANCE_TIMEOUT)
```
  `new_challenge` 的 teardown 刪除 `old` 時會得到 404，要確認它可以接受（不行就讓 teardown 忽略 404）。

- [ ] **Step 2: 前端**
  - meta 表單在名稱上方加 slug 欄位（`id="slug"`，label 用編輯頁命名空間新增的 `slug` 鍵）。
  - `saveMeta` 成功後，若 `toMeta(form).slug !== slug`：有未存的檔案修改時先以 `t("discardFile")` 確認，取消就停在原頁；接著 `router.replace(`/c/${新 slug}`)` 並結束，不再 `load()`。
  - 兩個語系刪除 `slug_immutable`，在 sync 的 `status` 加 `deleted_here`：en `"Deleted here (skipped)"`、zh-TW `"已在這裡刪除（略過）"`。

- [ ] **Step 3: README（EN + zh-TW）**：編輯頁可改 slug，改名後題目顯示「已變更」，重新發布後 CTFd 同一題改用新 image 名稱，舊 image 由清理移除；改名或刪除的題目，下次 Git 匯出會刪掉舊資料夾，匯出前的 Git 預覽標成 `deleted_here` 並略過；改名前的備份檔仍用舊 slug，還原會多出一題。中文依 zh-tw-writing 規範。

- [ ] **Step 4: 驗證**（dev VM）
  - `docker build frontend` 通過。
  - `sudo ./install.sh` rc 0，`sudo -u aps -H /opt/challsmith/tests/e2e/run.sh` 全部通過（含新測試）。
  - 手動：在編輯頁改 slug 存檔，網址換成新 slug；有未存檔案時會先詢問。

- [ ] **Step 5: Commit**：`feat(web): edit the slug in the challenge editor`
