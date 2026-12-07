# 預設 flag prefix 設定 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 設定頁可以設定預設的 flag prefix（預設 `CTF`），從範本建立的新題目都用它，專案裡現有的 `APS` 預設值、測試與文件全部改成 `CTF`。

**Architecture:** 設定存在 api 資料庫的 `settings` 表（key `challenge_defaults`），由新的 service 讀寫，`create_challenge` 讀它後傳給 `template_service.instantiate`。prefix 格式在 `ChallengeMeta` 驗證，設定頁、編輯頁儲存與匯入共用同一條規則。scenario 只改預設值。

**Tech Stack:** Python 3／FastAPI／Pydantic 2／SQLAlchemy、Go 1.27、Next.js 16／next-intl、pytest、Playwright（截圖，只在 VM 上執行）。

**Spec:** `docs/superpowers/specs/2026-12-07-flag-prefix-design.md`

## Global Constraints

- prefix 規則：`^[A-Za-z0-9_-]{1,32}$`，定義一次於 `backend/app/schemas/challenge_schema.py` 的 `FLAG_PREFIX_RE`，前端 `frontend/lib/flag.ts` 的 `isFlagPrefix` 用同一條規則。
- 預設值一律是 `CTF`：設定沒存過時、`ChallengeMeta.flag_prefix` 的預設、scenario `parseCommon` 的預設。
- API：`GET /settings/challenge-defaults` 回 `{"flag_prefix": "CTF"}`；`PUT /settings/challenge-defaults` 收 `{"flag_prefix": str}`，不合規則回 400、`code` 為 `invalid_flag_prefix`。設定存在 `settings` 表，key 為 `challenge_defaults`，值為 `{"flag_prefix": "<prefix>"}`。
- 只影響之後從範本建立的題目；資料庫裡已存在的題目（含存著 `APS` 的）不做任何遷移。編輯頁的 prefix 欄位保留。
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式；註解只寫程式看不出的原因。分層為 routes → services → repositories，模組以帶後綴的名稱匯入，不用 `as`。
- 前端文字走 next-intl，兩個語系的鍵一致；zh-TW 用台灣用語與專案用詞（「發佈」「instance」「新人」「出題者」）。文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`。
- 測試只用假資料，公開 repo 不能出現 VM 的真實 IP 或帳密；截圖上的 IP 換成 `192.168.56.20`。
- commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`（`<scratchpad>` 指 session 的 scratchpad 目錄，執行時由 controller 提供完整路徑），只有 controller 執行 install.sh。

## Review Focus

- 資料庫裡已存在、prefix 為 `APS` 的題目，升級後仍能正常開啟、編輯、發佈，flag 維持 `APS{...}`（Task 1 的測試、Task 6 的 VM 驗收）。
- 匯入或編輯時 prefix 帶空白、`{`、中文或超過 32 字：存檔被拒，錯誤訊息指出 `flag_prefix`（Task 1 的測試）。
- 設定從沒存過：建立題目得到 `CTF`，GET 回 `CTF`（Task 1 的測試）。
- 設定改成別的值之後建立題目：新題目用新值，舊題目不變（Task 1 的測試、Task 6）。
- 新人說明寫死 `CTF{...}`，出題者改了預設 prefix 時會不一致：出題說明要提醒同時修改 `infra/ctfd/index.md`（Task 4）。

---

### Task 1: api 的預設值設定與 prefix 驗證

**Files:**
- Modify: `backend/app/schemas/challenge_schema.py`（`FLAG_PREFIX_RE`、`flag_prefix` 預設與驗證）、`backend/app/services/template_service.py`（`instantiate` 多一個參數）、`backend/app/services/challenge_service.py`（`create_challenge` 讀設定）、`backend/app/main.py`（註冊 router）、`backend/app/services/errors.py`（docstring 加 `settings: invalid_flag_prefix`）
- Create: `backend/app/schemas/defaults_schema.py`、`backend/app/services/defaults_service.py`、`backend/app/api/routes/defaults.py`
- Test: `backend/tests/test_defaults.py`；更新 `backend/tests/test_challenge_format.py`、`backend/tests/test_publish.py` 裡預期 `APS` 的斷言

**Interfaces:**
- Produces：

```python
# challenge_schema.py
FLAG_PREFIX_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

# defaults_schema.py
class ChallengeDefaultsBody(BaseModel):
    flag_prefix: str

# defaults_service.py
DEFAULT_FLAG_PREFIX = "CTF"
def get_challenge_defaults(db: Session) -> dict            # {"flag_prefix": str}
def put_challenge_defaults(db: Session, flag_prefix: str) -> dict   # same shape; BadRequest(code="invalid_flag_prefix")

# template_service.py
def instantiate(name: str, slug: str, title: str, flag_prefix: str) -> tuple[ChallengeMeta, dict[str, bytes]]
```

- routes：`GET /settings/challenge-defaults`、`PUT /settings/challenge-defaults`，掛 `require_session`。

- [ ] **Step 1: 寫測試** `backend/tests/test_defaults.py`（登入的 client 比照 `test_challenges.py` 的 `api` fixture）：
  - `test_defaults_start_with_ctf`：GET 回 `{"flag_prefix": "CTF"}`。
  - `test_put_defaults_and_new_challenge_uses_it`：PUT `{"flag_prefix": "LAB"}` 回 200、`flag_prefix == "LAB"`；之後從 `php` 範本建立的題目，detail 的 `meta.flag_prefix == "LAB"`。
  - `test_existing_challenge_keeps_its_prefix`：先建立一題（得到 `CTF`），再 PUT `LAB`，那一題仍是 `CTF`。
  - `test_put_defaults_rejects`：`""`、`"A B"`、`"CTF{"`、`"中文"`、`"x" * 33` 都回 400、`code == "invalid_flag_prefix"`，GET 仍回原值。
  - `test_meta_rejects_bad_prefix`：以 `ChallengeMeta.model_validate` 驗證 `flag_prefix` 為 `"A B"` 時丟出含 `flag_prefix` 的 `ValidationError`；`"APS"` 與 `"my_lab-2"` 通過。
  - `test_requires_session`：沒登入的 GET 回 401。
- [ ] **Step 2: 跑測試確認失敗。**
- [ ] **Step 3: 實作。** `flag_prefix: str = "CTF"` 加 `field_validator`，錯誤訊息格式 `flag_prefix {v!r} must match {FLAG_PREFIX_RE.pattern}`（同 `_slug`）。`defaults_service` 以 `setting_repository.get/put(db, "challenge_defaults", …)` 讀寫，沒存過時回 `DEFAULT_FLAG_PREFIX`，PUT 先 strip 再驗證、`db.commit()`。`create_challenge` 把 `get_challenge_defaults(db)["flag_prefix"]` 傳給 `instantiate`，`instantiate` 不再讀範本的 `flag_prefix`。
- [ ] **Step 4: 把現有測試裡預期 `APS` 預設值的斷言改成 `CTF`**（`test_challenge_format.py` 的 `flag_prefix: APS` 輸出、`test_publish.py` 的 additional），明確寫出 `APS` 的測試資料（例如 `SPEC` 字串）可以保留，因為它代表已存在的題目。
- [ ] **Step 5: `sh <scratchpad>/vmtest.sh backend` 全部通過。**
- [ ] **Step 6: Commit** `feat(api): default flag prefix setting, CTF by default`

### Task 2: scenario 預設 prefix 改為 CTF

**Files:**
- Modify: `infra/scenarios/internal/scenario/config.go:53`、`config_test.go`、`flag_test.go`、`infra/scenarios/single/main_test.go`

- [ ] **Step 1: 更新測試**：`config_test.go` 斷言預設 `FlagPrefix == "CTF"`；`flag_test.go` 與 `single/main_test.go` 裡的 `APS` 改成 `CTF`（例如 `CTF{php_strcmp_array_3f9a1c07e2b84d65}`、`FLAG=CTF{`）。
- [ ] **Step 2: 跑測試確認預設值那個斷言失敗。**
- [ ] **Step 3: `parseCommon` 的預設 `FlagPrefix` 改成 `"CTF"`。**
- [ ] **Step 4: `sh <scratchpad>/vmtest.sh go` 全部通過，`gofmt -l .` 沒有輸出。**
- [ ] **Step 5: Commit** `feat(scenarios): default flag prefix CTF`

### Task 3: 設定頁的「題目預設值」

**Files:**
- Create: `frontend/app/api/settings/challenge-defaults/route.ts`（寫法同 `frontend/app/api/settings/network/route.ts`，只換路徑）、`frontend/lib/flag.ts`、`frontend/lib/flag.test.ts`
- Modify: `frontend/app/settings/page.tsx`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes：Task 1 的 API（經 BFF 為 `/api/settings/challenge-defaults`）。
- Produces：`export function isFlagPrefix(s: string): boolean`（`frontend/lib/flag.ts`，規則同 `FLAG_PREFIX_RE`，先 trim）。

- [ ] **Step 1: 寫 `flag.test.ts`**：`isFlagPrefix("CTF")`、`isFlagPrefix("my_lab-2")`、`isFlagPrefix(" CTF ")` 為 true；`""`、`"A B"`、`"CTF{"`、`"中文"`、`"x".repeat(33)` 為 false。
- [ ] **Step 2: 跑 node 測試確認失敗，實作 `flag.ts`，再跑到通過。**
- [ ] **Step 3: 設定頁加第二個 `panel`**，放在「題目連線」之後，結構比照第一個：標題、flag prefix 輸入框、說明、`isFlagPrefix` 為 false 時顯示提示、儲存按鈕、成功或失敗訊息（各自獨立，不共用第一個區塊的訊息狀態）。
- [ ] **Step 4: 訊息**（en 與 zh-TW 鍵相同）。zh-TW 文字：

| 鍵 | zh-TW |
|---|---|
| `settings.defaults` | 題目預設值 |
| `settings.flagPrefix` | flag prefix |
| `settings.flagPrefixHint` | 之後建立的題目會使用這個 prefix，flag 會是 {example} 的形式。已經建立的題目不受影響，可以在編輯頁個別修改。 |
| `settings.flagPrefixInvalid` | 只能使用英文字母、數字、_ 與 -，長度 1 到 32 個字元。 |
| `settings.defaultsSaved` | 已儲存，之後建立的題目會使用這個 prefix。 |
| `errors.invalid_flag_prefix` | flag prefix 只能使用英文字母、數字、_ 與 -，長度 1 到 32 個字元。 |

  `{example}` 由程式帶入，內容是目前輸入的 prefix 加上 `{...}`（例如 `CTF{...}`）；訊息字串裡不要直接寫 `{`、`}` 或反引號（next-intl 會把大括號當成變數，反引號會原樣顯示）。en 用對應的英文。
- [ ] **Step 5: `sh <scratchpad>/vmtest.sh frontend` 以 `docker build rc=0` 結束。**
- [ ] **Step 6: Commit** `feat(web): default flag prefix on the settings page`

### Task 4: 測試、文件與新人說明改為 CTF

**Files:**
- Modify: `tests/e2e/test_single.py`、`tests/e2e/test_multi.py`、`tests/e2e/test_webapp.py`、`tests/templates-smoke.sh`、`docs/en/reference.md`、`docs/zh-TW/reference.md`、`docs/en/authoring.md`、`docs/zh-TW/authoring.md`、`infra/ctfd/index.md`

- [ ] **Step 1: e2e 與冒煙測試**：所有 `APS{` 與 `APS\{` 改成 `CTF{`／`CTF\{`（e2e 的題目是新建立的，會拿到 `CTF`）；`templates-smoke.sh` 的 `FLAG='APS{smoke}'` 改成 `FLAG='CTF{smoke}'`。以 `python -m py_compile` 與 `bash -n` 檢查語法（e2e 由 controller 在 VM 上跑）。
- [ ] **Step 2: reference.md（中英）**：`FLAG` 的例子與 `flag_prefix` 一列改成 `CTF{...}`、預設 `CTF`。
- [ ] **Step 3: authoring.md（中英）的 `## The settings page`／`## 設定頁`**：補一段（不新增標題）說明「題目預設值」的 flag prefix：預設 `CTF`、只影響之後從範本建立的題目、已建立的題目在編輯頁個別修改、改了預設值時也要修改 `infra/ctfd/index.md` 裡寫給新人的 flag 格式（連到 [install 的 CTFd 首頁段落](…)，錨點要存在）。
- [ ] **Step 4: `infra/ctfd/index.md`（中英）**：`APS{...}` 改成 `CTF{...}`；「題目環境的規則」第一條改成以下文字（中文一字不改，英文對應）：
  - 中文：「題目環境預設約 10 分鐘後自動關閉，實際時間以題目顯示的倒數為準，時間快到時可以按 Renew 延長。已經關閉的話就再啟動一次，新的環境是全新的，port 也會改變，之前的進度不會保留。」
  - 英文：「An instance shuts down automatically after about 10 minutes by default; the countdown on the challenge shows the actual time, and Renew extends it before it runs out. Once it has shut down, launch it again: the new instance is fresh and uses a different port, so earlier progress is not kept.」
- [ ] **Step 5: 檢查**：`python tests/docs-check.py` 為 `docs check: OK`；改過的中文檔以 zh-tw-writing 檢查腳本檢查；`git grep -n "APS"` 只剩代表「已存在題目」的測試資料。
- [ ] **Step 6: Commit** `docs: CTF as the default flag prefix; Renew in the trainee page`

### Task 5: 重拍截圖

**Files:**
- Modify: `docs/images/en/{challenge-list,editor,publish,ctfd-instance}.png`、`docs/images/zh-TW/` 同名四張

- [ ] **Step 1:** controller 先把分支就地安裝到 VM（新的 api 才會讓新題目拿到 `CTF`）。
- [ ] **Step 2:** 用上一次的截圖腳本（scratchpad 的 `shots-task3/`）與同一批示範資料重拍八張，條件不變：1280×800、預設主題、截圖前把真實 IP 換成 `192.168.56.20` 並斷言已不含真實 IP、每張約 100 KB 以內、拍完刪除示範資料與帳號。編輯頁的 prefix 欄位要顯示 `CTF`。
- [ ] **Step 3:** 用 Read 工具逐張看過；`python tests/docs-check.py` 仍為 OK。
- [ ] **Step 4: Commit** `docs: retake screenshots with the CTF prefix`

### Task 6: 驗收（controller 執行）

- [ ] **Step 1:** VM 就地安裝後，資料庫裡已存在的題目（若有 `APS` 的題目）仍能開啟、編輯；完整 e2e 通過。
- [ ] **Step 2:** Playwright 檢查設定頁：題目預設值顯示 `CTF`，輸入 `A B` 顯示提示且儲存被拒，存 `LAB` 成功、重新整理後仍是 `LAB`，此時建立的新題目 prefix 為 `LAB`，最後改回 `CTF` 並刪除測試題目。
- [ ] **Step 3:** CTFd 首頁顯示 `CTF{...}` 與 Renew 的說明；`git diff main` 沒有 VM 的真實 IP。
