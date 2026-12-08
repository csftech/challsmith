# 掛載模式（ro／rw）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 多容器題目的每個掛載可以選 `ro` 或 `rw`（預設 `ro`），在 `challenge.yml` 寫成 `php:/app:rw`，編輯頁可以設定。

**Architecture:** 沿用現有的掛載字串，在後面加上可省略的模式。後端驗證並正規化（`:ro` 存成不帶模式），發布時在送給情境程式的設定帶 `"rw": true`，Go 情境程式依此決定掛載方的 `ReadOnly`。編輯頁多一個 `ro`／`rw` 下拉選單。

**Tech Stack:** Python 3／FastAPI／Pydantic 2、Go 1.27／Pulumi docker provider、Next.js 16／next-intl、pytest、node:test。

**Spec:** `docs/superpowers/specs/2026-12-08-mount-mode-design.md`

## Global Constraints

- 掛載格式：`<來源服務>:<絕對路徑>` 或 `<來源服務>:<絕對路徑>:<ro|rw>`。不寫模式等於 `ro`；`:ro` 驗證後存成不帶模式的形式；其他模式字串拒絕。路徑規則不變。
- 唯讀掛載的 `challenge.yml`、Git 匯出內容與 `content_hash` 必須和現在完全相同，既有的固定 hash 測試不能改。
- 送給情境程式的服務設定：讀寫時 `"mount": {"from": "<來源>", "path": "<路徑>", "rw": true}`，唯讀時不帶 `rw` 鍵。Go 的 `Mount` 欄位為 `RW bool`、JSON `rw,omitempty`。
- 編輯頁的模式選項文字直接寫 `ro`、`rw`，兩個語系都不翻譯，預設 `ro`。
- `nginx-php-db` 範本不改。
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式；註解只寫程式看不出的原因。分層為 routes → services → repositories，模組以帶後綴的名稱匯入，不用 `as`。
- 前端文字走 next-intl，兩個語系的鍵一致；zh-TW 用台灣用語與專案用詞（「發佈」「instance」「出題者」）。文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`。
- 測試只用假資料，公開 repo 不能出現 VM 的真實 IP 或帳密。
- commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`（`<scratchpad>` 由 controller 提供完整路徑），只有 controller 執行 install.sh。

## Review Focus

- 既有題目的 `mount: php:/app`：升級後仍是唯讀，`challenge.yml` 與 hash 不變（Task 1 的測試）。
- 同一組（來源、路徑）同時有 `ro` 與 `rw` 的掛載方：共用同一個 volume，各自依模式掛載（Task 2 的測試）。
- 編輯頁開啟一個 `rw` 掛載的題目，不改任何東西直接儲存：仍是 `rw`，不會悄悄變回 `ro`（Task 3 的測試）。
- 掛載來源在表單裡被改名或刪除：掛載連同模式一起清掉，不留下孤立的 `:rw`（Task 3 的測試）。
- 只升級後端、情境 image 還沒重建：舊的情境程式會忽略 `rw`，掛載方仍是唯讀。文件要說明 `install.sh` 會重建情境 image，清理頁也有重建按鈕（Task 4）。

---

### Task 1: 後端的掛載模式

**Files:**
- Modify: `backend/app/schemas/challenge_schema.py`（`ServiceSpec._mount` 驗證與註解）、`backend/app/services/publish_service.py`（`build_additional`）
- Test: `backend/tests/test_challenge_format.py`、`backend/tests/test_publish.py`

**Interfaces:**
- Produces：`ServiceSpec.mount` 為 `"<來源>:<路徑>"` 或 `"<來源>:<路徑>:rw"`（`:ro` 已正規化掉）。`ChallengeMeta` 層級用 `mount.split(":", 1)[0]` 取來源的寫法照舊可用。

- [ ] **Step 1: 寫測試**

```python
# test_challenge_format.py
def test_mount_mode():
    assert challenge_schema.ServiceSpec(name="db", mount="php:/app:rw").mount == "php:/app:rw"
    assert challenge_schema.ServiceSpec(name="web", mount="php:/app:ro").mount == "php:/app"
    assert challenge_schema.ServiceSpec(name="web", mount="php:/app").mount == "php:/app"

def test_mount_rw_roundtrip():
    meta = challenge_schema.parse_challenge_yml(MULTI).model_dump(mode="json")
    meta["services"][0]["mount"] = "php:/app:rw"
    meta = challenge_schema.ChallengeMeta.model_validate(meta)
    out = challenge_schema.dump_challenge_yml(meta)
    assert b"mount: php:/app:rw" in out
    assert challenge_schema.parse_challenge_yml(out) == meta
```

`test_mount_rejects_bad_format` 的參數拿掉 `"php:/app:ro"`，加上 `"php:/app:xx"`、`"php:/app:rw:x"`、`"php:/app:"`、`"php:/app:RW"`；錯誤訊息要能被 `match="mount .*clean absolute path"` 比對到，並提到可選的 `:ro`／`:rw`。`test_mount_rejects_bad_source` 再加一個 `"chain rw"` 案例：來源寫成 `web:/app:rw` 一樣被拒。

```python
# test_publish.py：test_build_additional_mount 旁邊新增
def test_build_additional_mount_rw(db):
    # 同 test_build_additional_mount，web 用 "php:/app"，db 用 "php:/app:rw"
    assert svcs["web"]["mount"] == {"from": "php", "path": "/app"}
    assert svcs["db"]["mount"] == {"from": "php", "path": "/app", "rw": True}
```

- [ ] **Step 2: `sh <scratchpad>/vmtest.sh backend -k mount` 新測試失敗。**

- [ ] **Step 3: 實作**：`_mount` 用 `split(":")` 拆成 2 或 3 段，第 3 段只能是 `ro` 或 `rw`，回傳時 `ro` 去掉；`build_additional` 依同樣拆法帶出 `rw`。`ServiceSpec.mount` 的註解改成說明格式與預設唯讀。

- [ ] **Step 4: `sh <scratchpad>/vmtest.sh backend` 全部通過（`test_hashing.py` 的固定 hash 不改）。**

- [ ] **Step 5: Commit** `feat(api): ro/rw mount mode`

### Task 2: 情境程式依模式掛載

**Files:**
- Modify: `infra/scenarios/internal/scenario/config.go`（`Mount` 加 `RW`、註解）、`infra/scenarios/multi/main.go`（`ReadOnly`）
- Test: `infra/scenarios/internal/scenario/config_test.go`、`infra/scenarios/multi/main_test.go`

**Interfaces:**
- Consumes：Task 1 送出的 JSON（`rw` 只在讀寫時出現）。
- Produces：`type Mount struct { From string; Path string; RW bool \`json:"rw,omitempty"\` }`

- [ ] **Step 1: 寫測試**
  - `config_test.go`：`TestParseMultiMountRW`，`{"from":"php","path":"/app","rw":true}` 解析成 `&Mount{From: "php", Path: "/app", RW: true}`；既有的 `TestParseMultiMount` 斷言 `RW` 為 false。
  - `main_test.go`：`TestMultiMountReadWrite`，服務為 web（entry，掛 php:/app）、php、db（掛 php:/app 且 `rw`）。斷言只建立 1 個 volume；web 的 mount `readOnly` 為 true；db 的 mount `readOnly` 為 false，`source` 是同一個 volume，`noCopy` 仍為 true，並依賴 `container-php`。

- [ ] **Step 2: `sh <scratchpad>/vmtest.sh go` 新測試失敗。**

- [ ] **Step 3: 實作**：`ReadOnly: pulumi.Bool(!m.RW)`；`Mount` 的註解改成「預設唯讀，`RW` 時讀寫」。

- [ ] **Step 4: `sh <scratchpad>/vmtest.sh go` 全部通過，`gofmt -l infra/scenarios` 沒有輸出。**

- [ ] **Step 5: Commit** `feat(scenarios): read-write mounts`

### Task 3: 編輯頁的模式選單

**Files:**
- Modify: `frontend/lib/mount.ts`、`frontend/app/c/[slug]/page.tsx`（`SvcForm`、`toForm`、`toMeta`、掛載列、新增服務的預設值）、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`
- Test: `frontend/lib/mount.test.ts`

**Interfaces:**
- Produces：

```ts
export function splitMount(mount: string | null): { from: string; path: string; rw: boolean }
export function joinMount(from: string, path: string, rw: boolean, others: string[]): string | null
```

- [ ] **Step 1: 寫測試**

```ts
assert.deepEqual(splitMount("php:/app"), { from: "php", path: "/app", rw: false });
assert.deepEqual(splitMount("php:/app:rw"), { from: "php", path: "/app", rw: true });
assert.deepEqual(splitMount(null), { from: "", path: "/app", rw: false });
assert.equal(joinMount("php", "/app", true, ["php"]), "php:/app:rw");
assert.equal(joinMount("php", "/app", false, ["php"]), "php:/app");
assert.equal(joinMount("php", "/app", true, ["db"]), null);
```

既有的兩個測試改成新簽章。

- [ ] **Step 2: 實作**：`SvcForm` 加 `mountRw: boolean`；掛載列在路徑欄位後面加 `<select aria-label={t("mountMode")}>`，選項值與文字都是 `ro`、`rw`，只在選了來源時顯示。新增鍵 `mountMode`（en `Mode`、zh-TW `模式`）；`mountHint` 改成 en `Mounts this path of the chosen service while the instance runs: ro read-only, rw read-write`、zh-TW `instance 執行時掛載所選服務在這個路徑的內容，ro 唯讀，rw 讀寫`。

- [ ] **Step 3: `sh <scratchpad>/vmtest.sh frontend` 以 `docker build rc=0` 結束。**

- [ ] **Step 4: Commit** `feat(web): ro/rw choice for mounts`

### Task 4: 文件

**Files:**
- Modify: `docs/en/authoring.md`、`docs/zh-TW/authoring.md`（「Mounting another service's folder」一節）、`docs/en/reference.md`、`docs/zh-TW/reference.md`（`mount` 那一列）

- [ ] **Step 1: authoring**：
  - 寫法：`php:/app` 唯讀，`php:/app:rw` 讀寫，編輯頁的模式選單對應同一件事。
  - 用途：讓掛載方寫進來源服務的資料夾，例如 db 寫進 php 的網站目錄。
  - 權限：掛載方以自己的使用者寫入（MariaDB 官方 image 是 `mysql`）。來源 image 裡沒有這個使用者，所以來源方的 Dockerfile 要用數字 uid 設定擁有者，或開放寫入權限，只開放需要的那個資料夾，做法和現有的上傳資料夾說明相同。附上查 uid 的指令，例如 `docker run --rm --entrypoint id mariadb:11 -u mysql`，不要在文件寫死數字。
  - 升級：情境 image 要重建才會支援 `rw`，`install.sh` 會重建，清理頁也有重建按鈕。
- [ ] **Step 2: reference**：`mount` 那一列的格式加上可省略的 `"rw": true`，並把「read-only」改成「read-only unless `rw` is true」。
- [ ] **Step 3: `python tests/docs-check.py` 輸出 `docs check: OK`；zh-TW 段落用 zh-tw-writing 的 `check_zh.py` 檢查。**
- [ ] **Step 4: Commit** `docs: ro/rw mounts`

### Task 5: VM 驗收（controller）

- [ ] **Step 1:** VM 上原地執行 `sudo ./install.sh`：rc 0，沒有重新產生密碼，情境 image 重建。
- [ ] **Step 2:** 完整 e2e 全數通過，沒有殘留。
- [ ] **Step 3:** 從 `nginx-php-db` 建立一題，db 的掛載設為 php `/app`、`rw`，發布並開 instance：
  - 在 db 容器裡寫一個純文字檔到 `/app`，從 instance 的網址讀得到這個檔案。
  - 在 web 容器裡寫入 `/app` 失敗（唯讀）。
  - 文件裡查 uid 的指令在 VM 上實際可用。
- [ ] **Step 4:** 既有題目照常發布與開 instance；編輯頁開啟該題，模式顯示 `rw`，不改直接儲存後仍是 `rw`。
- [ ] **Step 5:** 清掉驗收用的題目與 instance。
