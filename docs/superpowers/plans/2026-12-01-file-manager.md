# 編輯頁的檔案管理 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 編輯頁的檔案列表改成樹狀結構（修正縮排），並提供搬移／改名、拖曳、多選、複製、刪除資料夾與多選刪除、上傳跟著選取的資料夾、從桌面拖檔案上傳、下載（單檔或 zip）與篩選。

**Architecture:** 後端新增 `file_service`：把「項目」（檔案或資料夾前綴）展開成檔案，算出一次 `put_files(put, remove)` 要寫入與刪除的路徑，所有檢查都在寫入前完成；新路由 `files-move`、`files-delete`、`files-archive` 經 BFF 轉送。前端把樹狀結構的計算放在純函式 `lib/tree.ts`（node 測試），畫面在 `components/file-tree.tsx`，操作與 API 呼叫留在編輯頁；拖曳用原生 HTML5 拖放。

**Tech Stack:** FastAPI、Pydantic v2、SQLAlchemy、Python `zipfile`、Next.js 16、next-intl、node --test。

**Spec:** `docs/superpowers/specs/2026-12-01-file-manager-design.md`

## Global Constraints

- 合法路徑只有 `shared/...` 與 `services/<自行建置服務>/...`，一律經 `challenge_service.service_path` 檢查；根資料夾是 `shared` 與 `services/<服務>`（剛好這兩段），不能當搬移或複製的來源，可以當目的地與刪除對象。
- 每個操作是一次交易：所有檢查在寫入前完成，被拒絕的請求不改任何檔案。
- 錯誤：衝突回 409 `file_conflict`，`detail = {"conflicts": [排序過的路徑]}`（帶 `overwrite: true` 時不檢查）；根資料夾當來源、搬進自己底下、重複目標、來源等於目標、檔案與資料夾同名回 400 `invalid_move`；項目不存在回 404 `file_not_found`；路徑不合規則回 400 `invalid_path`。
- 搬移時刪除的路徑要排除同時是目標的路徑（連鎖搬移、互換）。
- 打包下載：zip 內的路徑相對於所有項目的共同上層資料夾；回應 `Content-Disposition: attachment; filename="<slug>.zip"`。
- 拖曳用原生 HTML5 拖放，不新增前端套件。
- 不做：快速鍵、空資料夾、復原、從桌面拖整個資料夾上傳。
- 分層：routes → services → repositories／clients；模組以帶後綴的名稱匯入，不用 `as`。前端文字一律走 next-intl，`en.json` 與 `zh-TW.json` 的鍵必須一致。
- 測試只用假帳密。commit 結尾加上實作者自己模型的 `Co-Authored-By`，LF，不 push。
- 後端測試 `sh backend/tests/run.sh`、前端 `docker build frontend`，都在 dev VM 上以 aps 執行（臨時容器，不碰 challsmith stack）。

## Review Focus

- 互換兩個檔案（`a → b`、`b → a`）：目標雖已存在，但同時是來源，不算衝突，結果互換（Task 1）。
- 把檔案搬成某個已存在的資料夾名稱，或把資料夾搬成某個已存在的檔案名稱：400 `invalid_move`，不改任何檔案（Task 1）。
- 編輯器開著、尚未存檔的檔案所在的資料夾被搬移或刪除：先詢問；搬移後編輯器改開新路徑，刪除後關閉（Task 4，Task 7 用 Playwright 確認）。
- 很深、很長的路徑：樹狀列表不換行、縮排對應層級，可以橫向捲動（Task 3，Task 7 截圖確認）。
- 空的 `shared` 根資料夾：仍顯示在列表，可以拖進去或上傳進去（Task 3 的 `buildTree` 測試、Task 5）。

---

### Task 1: 後端搬移與複製

**Files:**
- Create: `backend/app/schemas/file_schema.py`、`backend/app/services/file_service.py`
- Modify: `backend/app/api/routes/challenges.py`、`backend/app/services/errors.py`（docstring 加入新錯誤碼）
- Test: `backend/tests/test_files.py`

**Interfaces:**
- Produces:
  - `file_schema.MoveItem(src: str, dst: str)`；`file_schema.MoveBody(items: list[MoveItem]（1–2000 筆）, mode: Literal["move", "copy"] = "move", overwrite: bool = False)`（三個模型都 `extra="forbid"`）；`file_schema.PathsBody(paths: list[str]（1–2000 筆）)`
  - `file_service.entry_files(files: dict[str, bytes], path: str) -> list[str]`：`path` 是檔案就回 `[path]`，是資料夾就回它底下所有檔案（排序），都不是就 `NotFound(code="file_not_found")`。
  - `file_service.move(db, slug: str, body: MoveBody) -> list[str]`：回傳寫入的目標路徑（排序）。
  - 路由 `POST /challenges/{slug}/files-move`，body `MoveBody`，回 `{"files": [...]}`。

- [ ] **Step 1: 寫測試**（`make(api, slug, template)` 與 zip 上傳的寫法照 `test_challenges.py`）

```python
def test_move_file_rename(api):            # services/app/index.php -> services/app/home.php；舊路徑消失，內容相同
def test_move_folder_deep(api):            # 上傳多層 zip 到 services/app/site，整個資料夾搬到 shared/web；所有檔案相對路徑不變
def test_move_many_into_folder(api):       # 兩個項目各搬到 shared/x/<名稱>
def test_move_chain_and_swap(api):         # a->b 與 b->c 一次完成；另一題 a<->b 互換，overwrite=False 也成功
def test_copy_keeps_source(api):           # mode="copy"：檔案與資料夾都複製，來源不變
def test_conflict_lists_all_then_overwrite(api):
    # 目標已有兩個檔案：409，r.json()["code"] == "file_conflict"，detail["conflicts"] 為兩個路徑（排序），檔案不變
    # 同一請求帶 overwrite=True：200，目標內容為來源內容
@pytest.mark.parametrize("src,dst", [
    ("shared", "shared/x"), ("services/app", "shared/app"),          # 根資料夾當來源
    ("shared/d", "shared/d/sub"),                                    # 搬進自己底下
    ("shared/d/f.txt", "shared/d/f.txt"),                            # 來源等於目標
    ("shared/f.txt", "shared/d"),                                    # 檔案搬成已存在的資料夾名稱
    ("shared/d", "shared/f.txt"),                                    # 資料夾搬成已存在的檔案名稱
])
def test_move_invalid(api, src, dst):      # 400 invalid_move，檔案不變
def test_move_duplicate_targets(api):      # 兩個來源搬到同一目標：400 invalid_move
@pytest.mark.parametrize("dst", ["challenge.yml", "shared/../x", "services/nope/x", "other/x"])
def test_move_bad_target(api, dst):        # 400 invalid_path，檔案不變；有 image 的服務資料夾當目標也是 400
def test_move_missing_source(api):         # 404 file_not_found，檔案不變
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_files.py`
Expected: FAIL（路由不存在，404/405）。

- [ ] **Step 3: 實作**

- `move` 的順序：載入題目 → 每個 `src` 經 `service_path(..., need_rest=False)` 正規化、不得是根資料夾（`shared` 或剛好兩段的 `services/<x>`），用 `entry_files` 展開 → 每個 `dst` 經 `service_path(..., need_rest=True)` → 檔案逐一換前綴得到目標 → 檢查重複目標、來源等於目標、資料夾搬進自己底下 → 檢查檔案與資料夾同名（目標路徑等於任何一個保留下來的檔案的上層前綴，或任何保留下來的檔案路徑是目標的上層前綴；「保留下來」= 現有檔案扣掉這次搬走的來源）→ 未帶 `overwrite` 時，目標已存在且不在搬走的來源裡就收集為衝突 → 一次 `put_files(db, ch, put, remove)`，`remove = 來源 - 目標`（複製時為空）→ commit。
- 錯誤用 `services/errors.py` 既有的 `BadRequest`／`Conflict`／`NotFound` 與上面的 code。

- [ ] **Step 4: 跑測試確認通過**

Run: `sh backend/tests/run.sh`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend
git commit -m "feat(api): move and copy challenge files and folders"
```

### Task 2: 後端刪除與打包下載

**Files:**
- Modify: `backend/app/services/file_service.py`、`backend/app/utils/archive_util.py`、`backend/app/api/routes/challenges.py`
- Test: `backend/tests/test_files.py`、`backend/tests/test_archive.py`

**Interfaces:**
- Consumes: Task 1 的 `entry_files`、`PathsBody`。
- Produces:
  - `file_service.delete(db, slug: str, paths: list[str]) -> list[str]`（回傳刪掉的檔案，排序）；路由 `POST /challenges/{slug}/files-delete`，body `PathsBody`，回 `{"removed": [...]}`。
  - `archive_util.make_zip(files: dict[str, bytes]) -> bytes`（`ZIP_DEFLATED`，依路徑排序寫入）。
  - `file_service.archive(db, slug: str, paths: list[str]) -> bytes`；路由 `POST /challenges/{slug}/files-archive`，body `PathsBody`，回 `application/zip` 與 `Content-Disposition: attachment; filename="<slug>.zip"`。

- [ ] **Step 1: 寫測試**

```python
def test_delete_folder_and_files(api):     # 一個資料夾加一個檔案一次刪除；回傳的 removed 正確，其他檔案還在
def test_delete_root_contents(api):        # paths=["shared"] 刪掉 shared 底下全部
def test_delete_missing_is_atomic(api):    # 其中一個不存在：404 file_not_found，任何檔案都沒刪
def test_delete_bad_path(api):             # "challenge.yml"、".." 開頭：400 invalid_path
def test_archive_folder(api):              # paths=["shared/web"]：zip 內為 "web/..."；Content-Disposition 含 '<slug>.zip'
def test_archive_mixed(api):               # 跨 services/app 與 shared 的項目：zip 內為完整路徑（共同上層是空的）
def test_archive_missing(api):             # 404 file_not_found
```

```python
# test_archive.py
def test_make_zip_roundtrip():
    files = {"b/x.txt": b"1", "a.txt": b"2"}
    assert archive_util.extract_zip(archive_util.make_zip(files)) == files
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `sh backend/tests/run.sh tests/test_files.py tests/test_archive.py`
Expected: 新測試 FAIL。

- [ ] **Step 3: 實作**

共同上層資料夾：每個項目取它的上層（檔案取所在資料夾，資料夾取它的上一層），再取這些的 `posixpath.commonpath`，zip 內路徑為檔案路徑去掉這個前綴。

- [ ] **Step 4: 跑測試確認通過**

Run: `sh backend/tests/run.sh`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend
git commit -m "feat(api): delete and download challenge files and folders"
```

### Task 3: 樹狀檔案列表

**Files:**
- Create: `frontend/lib/tree.ts`、`frontend/lib/tree.test.ts`、`frontend/components/file-tree.tsx`
- Modify: `frontend/app/c/[slug]/page.tsx`（以 `FileTree` 取代 `.tree` 的平面列表）、`frontend/app/globals.css`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Produces:
  - `type TreeNode = { kind: "group" | "root" | "folder" | "file"; name: string; path: string; size?: number; children: TreeNode[] }`（`group` 只有 `services`，`path` 為 `"services"`）
  - `buildTree(files: { path: string; size: number }[], roots: string[], filter?: string): TreeNode[]`：`roots` 為 `["shared", "services/<名稱>", ...]`，一律出現；同一層資料夾在前、檔案在後，各自依名稱排序；`filter` 不分大小寫比對完整路徑，只留符合的檔案與它們的上層。
  - `parentDir(path: string): string`、`baseName(path: string): string`、`isUnder(path: string, folder: string): boolean`
  - `FileTree` props：`nodes`、`openPath`、`selected: string | null`、`checked: Set<string>`、`collapsed: Set<string>`、`onOpen(path)`、`onSelect(path)`、`onToggleCheck(path)`、`onToggleCollapse(path)`；Task 5 會再加拖曳相關的 props。

- [ ] **Step 1: 寫測試**（`node --test` 寫法照 `lib/order.test.ts`）

```ts
test("buildTree nests folders, folders before files, names only", ...)  // services/app/b.php、services/app/a/x.css → app 底下先 a/ 再 b.php
test("buildTree always shows roots, even empty shared", ...)            // files 只有 services/app/Dockerfile，roots 含 shared → 有 kind "root" 的 shared，children 為空
test("services is a group holding service roots", ...)
test("filter keeps matches and their parents, case-insensitive", ...)   // filter "CSS" 只留 .css 與其上層
test("parentDir / baseName / isUnder", ...)                              // isUnder("shared/ab", "shared/a") 為 false
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `docker build frontend`（在 VM 上用 `vmtest.sh frontend`）
Expected: 新測試 FAIL（模組不存在）。

- [ ] **Step 3: 實作**

- `FileTree`：每一行有展開箭頭（資料夾）、勾選框（`group` 沒有）、名稱、檔案大小；縮排依層級；資料夾預設展開（`collapsed` 為空）；點檔案呼叫 `onOpen`，點資料夾呼叫 `onSelect` 與 `onToggleCollapse`。名稱不換行（`white-space: nowrap`），列表可以橫向捲動。
- 編輯頁加入篩選框（`t("filter")` placeholder）與 `checked`、`collapsed`、`selected` 狀態；`roots` 由 `shared` 與自行建置服務組成。現有的開檔、存檔、刪除單一檔案與上傳在這個任務維持可用。

- [ ] **Step 4: 驗證**

Run: `docker build frontend`
Expected: 成功，node 測試全過，翻譯鍵一致。

- [ ] **Step 5: Commit**

```bash
git add frontend
git commit -m "feat(web): file tree in the challenge editor"
```

### Task 4: 檔案操作、衝突確認與上傳目的地

**Files:**
- Create: `frontend/app/api/challenges/[slug]/files-move/route.ts`、`frontend/app/api/challenges/[slug]/files-delete/route.ts`、`frontend/app/api/challenges/[slug]/files-archive/route.ts`
- Modify: `frontend/app/c/[slug]/page.tsx`、`frontend/lib/tree.ts`（加 `targetsFor`）、`frontend/lib/tree.test.ts`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`、`README.md`、`README_ZH-TW.md`

**Interfaces:**
- Consumes: Task 1–2 的三個路由與錯誤格式；Task 3 的 `FileTree` 與狀態。
- Produces: `targetsFor(items: string[], destDir: string): { src: string; dst: string }[]`（每個項目到 `<destDir>/<baseName>`）；編輯頁的 `runMove(items: { src: string; dst: string }[], copy: boolean)`，Task 5 的拖曳會呼叫它。

- [ ] **Step 1: 寫測試**

```ts
test("targetsFor moves each item under the destination", ...)  // ["shared/a", "services/app/b.php"], "shared/x" → shared/x/a、shared/x/b.php
```

- [ ] **Step 2: 實作**

- BFF 路由照 `upload/route.ts` 的寫法轉送 POST（`badSegment(slug)` 檢查、`forwardInit(req)`、`passBack`）。
- 工具列：「搬移／改名」（只有一個項目時可用，`prompt` 預先填目前路徑）、「搬移到…」「複製到…」（輸入目的資料夾；只有一個項目時，「複製到…」也接受完整新路徑）、「刪除」（確認後呼叫 `files-delete`）、「下載」（單一檔案用現有的讀檔 API，其他呼叫 `files-archive`，兩者都以 blob 下載，zip 檔名為單一項目的名稱或 slug 加 `.zip`）。作用對象：有勾選時為已勾選的項目，否則為目前選取的那一行。
- 409 `file_conflict`：`confirm` 列出 `detail.conflicts`，確認後帶 `overwrite: true` 重送（同孤兒檔案流程）。
- 未存檔保護：編輯器開著的檔案有未存檔修改，且它在操作的項目裡（`isUnder`）時，先 `confirm`；搬移成功後改開新路徑，刪除後關閉編輯器。操作後清掉勾選並重新載入列表。
- 上傳目的地：選取資料夾時設為那個資料夾，選取檔案時設為它所在的資料夾（下拉選單與子資料夾欄位隨之更新，仍可手動改）。
- 翻譯：工具列文字、輸入提示、衝突確認、刪除確認、`errors.invalid_move`、`errors.file_conflict`、`errors.file_not_found`（若尚未存在）。
- README（英文與中文）撰寫步驟補一段：樹狀列表、勾選、搬移／改名、複製、刪除、下載、篩選、拖曳與從桌面拖檔案上傳、衝突時詢問覆蓋。

- [ ] **Step 3: 驗證**

Run: `docker build frontend`
Expected: 成功。

- [ ] **Step 4: Commit**

```bash
git add frontend README.md README_ZH-TW.md
git commit -m "feat(web): move, copy, delete and download in the file tree"
```

### Task 5: 拖曳搬移與從桌面拖檔案上傳

**Files:**
- Modify: `frontend/components/file-tree.tsx`、`frontend/app/c/[slug]/page.tsx`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes: Task 4 的 `runMove`、`targetsFor`；現有的上傳函式（改成接受目的資料夾與 `File`）。
- Produces: `FileTree` 新 props `onDropItems(items: string[], destDir: string)`、`onDropFiles(files: File[], destDir: string)`。

- [ ] **Step 1: 實作**

- 列表內拖曳：`draggable` 的行（根資料夾與 `group` 除外）；`dragstart` 時若該行已勾選就帶上所有勾選項目，否則只有自己，資料放在自訂 MIME 型別 `application/x-challsmith-paths`；`dragover` 在資料夾行（根資料夾含在內）上 `preventDefault` 並加上高亮，放在檔案行上等於放在它所在的資料夾；`drop` 時呼叫 `onDropItems`。不能放進自己或自己底下（`isUnder`），這種情況不顯示可放下。
- 桌面檔案：`drop` 的 `dataTransfer.files` 有檔案時呼叫 `onDropFiles`，逐一用現有上傳 API 上傳到那個資料夾（`.zip` 照現有規則解壓縮）；`dataTransfer.items` 裡有資料夾（`webkitGetAsEntry()?.isDirectory`）時不上傳，顯示 `t("dropFolderHint")`。
- 頁面其他地方放下檔案不觸發瀏覽器開檔（列表外的 `dragover`/`drop` 不處理即可，不要全域攔截）。

- [ ] **Step 2: 驗證**

Run: `docker build frontend`
Expected: 成功。

- [ ] **Step 3: Commit**

```bash
git add frontend
git commit -m "feat(web): drag to move and drop files to upload in the file tree"
```

### Task 6: e2e 經由 BFF 的檔案操作

**Files:**
- Modify: `tests/e2e/test_webapp.py`

- [ ] **Step 1: 寫測試**（需要安裝好的 stack，Task 7 執行）

```python
def test_file_operations(web, new_challenge):
    # php 範本；上傳 zip（site/a.php、site/css/s.css）到 services/app
    # files-move：services/app/site → shared/site，回 200，GET shared/site/css/s.css 內容正確
    # files-move mode="copy"：shared/site/a.php → shared/b.php；再做一次 → 409 file_conflict；帶 overwrite → 200
    # files-archive ["shared/site"]：zipfile 讀得到 site/a.php、site/css/s.css
    # files-delete ["shared/site", "shared/b.php"]：之後 GET 回 404
```

- [ ] **Step 2: Commit**

```bash
git add tests/e2e/test_webapp.py
git commit -m "test(e2e): file operations through the web app"
```

### Task 7: 最終驗收與資安檢測（由 controller 執行）

- [ ] SDD 整體審查與修正之後，用最強的模型、最高 effort 做一次資安檢測（使用者要求），範圍是整個分支，重點：路徑穿越與正規化、根資料夾與 image 服務的限制、覆蓋與連鎖搬移造成的資料遺失、檔案與資料夾同名、zip 打包（大小、路徑）、BFF 轉送與 Origin 檢查、前端把伺服器回來的路徑放進畫面（XSS）、大量項目造成的負載。發現的問題修正並重新驗證後才開 PR。
- [ ] VM：原地升級安裝 rc 0、沒有重新產生密碼；e2e 全數通過（含 `test_file_operations`）。
- [ ] Playwright：上傳多層 zip 後縮排正確且長名稱不換行；A 改名資料夾；B 拖曳到資料夾；C 多選搬移；衝突時詢問覆蓋；複製；刪除資料夾與多選刪除；上傳跟著選取的資料夾；從桌面拖檔案上傳到空的 `shared`；下載單檔與 zip；篩選；編輯器開著且未存檔的檔案所在資料夾被搬移時先詢問，搬移後改開新路徑；zh-TW 與 en 文字正確。
