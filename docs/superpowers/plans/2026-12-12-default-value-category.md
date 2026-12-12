# 新題目的預設分數與分類 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 設定頁的「題目預設值」新增分數（預設 10）與分類（預設 `Lab`），從範本建立的新題目都使用這兩個值，範本不再各自指定分類。

**Architecture:** 沿用 `settings` 表裡 key 為 `challenge_defaults` 的設定，`defaults_service` 多讀寫兩個欄位，`create_challenge` 把三個值都傳給 `template_service.instantiate`。前端設定頁在同一個區塊加兩個欄位，輸入檢查放在 `frontend/lib/defaults.ts`。

**Tech Stack:** Python 3／FastAPI／Pydantic 2／SQLAlchemy、Next.js 16／next-intl、pytest、node:test。

**Spec:** `docs/superpowers/specs/2026-12-12-default-value-category-design.md`

## Global Constraints

- 預設值：分數 `10`、分類 `Lab`，flag prefix 維持 `CTF`。常數放在 `backend/app/services/defaults_service.py`：`DEFAULT_VALUE = 10`、`DEFAULT_CATEGORY = "Lab"`、`MAX_CATEGORY = 80`。
- API：`GET /settings/challenge-defaults` 回 `{"flag_prefix": "CTF", "value": 10, "category": "Lab"}`。`PUT` 收 `{"flag_prefix": str, "value": StrictInt, "category": str}`，三個欄位都必填，缺欄位或型別不對由 Pydantic 回 422。
- 檢查順序是 flag prefix、分數、分類。flag prefix 規則不變（`invalid_flag_prefix`）。分數小於 1 回 400、`code` 為 `invalid_value`。分類去掉前後空白後，以 Python `len` 計算的長度要在 1 到 80 之間，否則回 400、`code` 為 `invalid_category`。儲存的是去掉空白後的值，任何一項不合格就整筆不存。
- 已存的設定缺少 `value` 或 `category`（從舊版升級）時，讀取時補上預設值。
- `template.yml` 的 `category` 不再讀取，`backend/templates/tcp/template.yml` 拿掉 `category: Pwn`。
- 前端輸入檢查與後端一致：分數是去掉空白後全為數字、值至少 1 的安全整數。分類去掉空白後以 code point 計算長度（`[...text].length`，與 Python `len` 相同），要在 1 到 80 之間。
- 介面用詞沿用編輯頁：英文 `Points`、`Category`，中文「分數」「分類」。兩個語系的訊息鍵要一致，zh-TW 用台灣用語。
- 只影響之後從範本建立的題目，已建立或匯入的題目不做任何遷移，編輯頁不變。
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式，註解只寫程式看不出的原因。分層為 routes → services → repositories，模組以帶後綴的名稱匯入，不用 `as`。
- 文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`。
- 測試只用假資料。commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`。

## Review Focus

- 從舊版升級，設定只有 `flag_prefix`：GET 要補上 10 與 `Lab`，建立題目也用這兩個值（Task 1 的 `test_stored_defaults_from_an_older_version`）。
- 分類只有空白、或剛好 80／81 個中文字或 emoji：前後端判斷要一致（Task 1 與 Task 2 的測試）。
- 不是從設定頁送出的請求，分數是字串、小數、布林或 `null`：回 422，不存（Task 1 的 `test_put_defaults_rejects_non_integer_value`）。
- 用 `tcp` 範本建立題目：分類是設定值，不是 `Pwn`（Task 1 的 `test_tcp_challenge_gets_the_default_category`）。
- 三個欄位有一個不合格：其他欄位也不能被存進去（Task 1 的各個拒絕測試都斷言 GET 不變）。

---

### Task 1: 後端的預設值與建立題目

**Files:**
- Modify: `backend/app/schemas/defaults_schema.py`、`backend/app/services/defaults_service.py`、`backend/app/api/routes/defaults.py`、`backend/app/services/template_service.py`、`backend/app/services/challenge_service.py`（`create_challenge` 讀設定的地方）、`backend/app/services/errors.py`（docstring 的 settings 那行加上 `invalid_value invalid_category`）、`backend/templates/tcp/template.yml`
- Test: `backend/tests/test_defaults.py`、`backend/tests/test_templates.py`

**Interfaces:**
- Produces: `defaults_service.get_challenge_defaults(db) -> dict`，回傳 `{"flag_prefix": str, "value": int, "category": str}`。`defaults_service.put_challenge_defaults(db, flag_prefix: str, value: int, category: str) -> dict`。`template_service.instantiate(name: str, slug: str, title: str, flag_prefix: str, value: int, category: str)`，回傳值不變。`ChallengeDefaultsBody` 有 `flag_prefix: str`、`value: StrictInt`、`category: str`。

- [ ] **Step 1: 改寫與新增測試**

`test_defaults.py` 頂端加上：

```python
START = {"flag_prefix": "CTF", "value": 10, "category": "Lab"}
FULL = {"flag_prefix": "LAB", "value": 25, "category": "Web"}

def meta_of(api, slug):
    return api.get(f"/challenges/{slug}").json()["meta"]
```

原有測試改成下列內容（`prefix_of` 換成 `meta_of`），並新增其餘測試：

```python
def test_defaults_start_with_ctf_10_and_lab(api):
    assert api.get(URL).json() == START

def test_put_defaults_and_new_challenge_uses_them(api):
    r = api.put(URL, json=FULL)
    assert r.status_code == 200 and r.json() == FULL
    assert make(api, "c1", "php").status_code == 200
    meta = meta_of(api, "c1")
    assert (meta["flag_prefix"], meta["value"], meta["category"]) == ("LAB", 25, "Web")

def test_put_defaults_strips_the_text(api):
    assert api.put(URL, json={**FULL, "flag_prefix": " LAB ", "category": "  Web  "}).json() == FULL
    assert api.get(URL).json() == FULL

def test_existing_challenge_keeps_its_values(api):
    make(api, "c1")
    api.put(URL, json=FULL)
    meta = meta_of(api, "c1")
    assert (meta["flag_prefix"], meta["value"], meta["category"]) == ("CTF", 10, "Lab")

@pytest.mark.parametrize("bad", ["", "A B", "CTF{", "中文", "x" * 33])
def test_put_defaults_rejects(api, bad):          # 原本的 flag prefix 測試，body 改成 {**FULL, "flag_prefix": bad}
    ...                                            # 斷言 400、code invalid_flag_prefix、GET == START

@pytest.mark.parametrize("bad", [0, -1])
def test_put_defaults_rejects_value(api, bad):     # {**FULL, "value": bad}：400、invalid_value、GET == START

@pytest.mark.parametrize("bad", [1.5, "10", True, None])
def test_put_defaults_rejects_non_integer_value(api, bad):   # 422、GET == START

@pytest.mark.parametrize("bad", ["", "   ", "x" * 81, "中" * 81])
def test_put_defaults_rejects_category(api, bad):  # 400、invalid_category、GET == START

def test_put_defaults_accepts_80_characters(api):  # {**FULL, "category": "中" * 80}：200，GET 的 category 是它

def test_put_defaults_needs_every_field(api):      # PUT {"flag_prefix": "LAB"}：422，GET == START

def test_stored_defaults_from_an_older_version(api, db):
    setting_repository.put(db, defaults_service.KEY, {"flag_prefix": "OLD"})
    db.commit()
    assert api.get(URL).json() == {"flag_prefix": "OLD", "value": 10, "category": "Lab"}

def test_tcp_challenge_gets_the_default_category(api):
    assert make(api, "t1", "tcp").status_code == 200
    assert meta_of(api, "t1")["category"] == "Lab"
```

檔案裡其餘用到 `{"flag_prefix": ...}` 當 PUT body 或 GET 斷言的測試，一律改用帶齊三個欄位的 body 與 `START`／`FULL`。`test_templates.py` 的 `instantiate` 呼叫全部加上 `10, "Lab"` 兩個參數，`assert meta.category == ("Pwn" if name == "tcp" else "Web")` 改成 `assert (meta.value, meta.category) == (10, "Lab")`。

- [ ] **Step 2: 執行測試，確認失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k "'defaults or templates'"`
Expected: 新的與改過的測試 FAIL（GET 少了兩個欄位、`instantiate` 參數不符）。

- [ ] **Step 3: 實作**

`defaults_schema`、`defaults_service`、路由依 Interfaces 擴充，`get_challenge_defaults` 對缺少的欄位補預設值。`instantiate` 用參數的 `value`、`category`，不再讀 `spec` 的 `category`。`create_challenge` 讀一次設定後，以關鍵字參數把三個值傳給 `instantiate`。`tcp` 的 `template.yml` 拿掉 `category: Pwn`。

- [ ] **Step 4: 執行測試，確認通過**

Run: `sh <scratchpad>/vmtest.sh backend -k "'defaults or templates'"`，再跑完整的 `sh <scratchpad>/vmtest.sh backend`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend/
git commit -m "feat(settings): default points and category for new challenges"
```

### Task 2: 設定頁欄位與文件

**Files:**
- Create: `frontend/lib/defaults.ts`、`frontend/lib/defaults.test.ts`
- Modify: `frontend/app/settings/page.tsx`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`、`docs/en/authoring.md`、`docs/zh-TW/authoring.md`

**Interfaces:**
- Consumes: Task 1 的 API（GET 與 PUT 都是三個欄位）。
- Produces: `isChallengeValue(text: string): boolean`、`isCategory(text: string): boolean`，都在 `frontend/lib/defaults.ts`。

- [ ] **Step 1: 寫失敗的測試**

`defaults.test.ts`，寫法比照 `flag.test.ts`：

```ts
test("isChallengeValue accepts whole numbers of 1 or more", () => {
  for (const ok of ["10", " 10 ", "1"]) assert.equal(isChallengeValue(ok), true, ok);
  for (const bad of ["0", "-1", "1.5", "", "abc", "9007199254740993"]) assert.equal(isChallengeValue(bad), false, bad);
});
test("isCategory counts 1 to 80 characters after trimming, as Python does", () => {
  for (const ok of ["Lab", " Lab ", "x".repeat(80), "中".repeat(80), "😀".repeat(80)]) assert.equal(isCategory(ok), true);
  for (const bad of ["", "   ", "x".repeat(81), "😀".repeat(81)]) assert.equal(isCategory(bad), false);
});
```

- [ ] **Step 2: 執行，確認失敗**

Run: `sh <scratchpad>/vmtest.sh frontend`
Expected: build 失敗，找不到 `./defaults.ts`。

- [ ] **Step 3: 實作輸入檢查與設定頁**

- `defaults.ts` 依 Global Constraints 的規則實作兩個函式。
- 設定頁：`Defaults` 型別加 `value: number` 與 `category: string`。分數用文字狀態，載入時填 `String(defaults.value)`。在 flag prefix 的提示下方依序加上分數欄位（`id="default-value"`、`inputMode="numeric"`）與分類欄位（`id="default-category"`），各自在不合格時顯示錯誤，再加一行 `defaultsHint`。三個欄位都合格才能按儲存。PUT body 是 `{flag_prefix: flagPrefix.trim(), value: Number(valueText.trim()), category: category.trim()}`，存檔後用回應更新三個狀態。
- 訊息（settings 區塊放在 `flagPrefixInvalid` 之後，錯誤代碼放在 `errors` 的 `invalid_flag_prefix` 之後），文字如下：

| 鍵 | en | zh-TW |
|---|---|---|
| `defaultValue` | Points | 分數 |
| `defaultValueInvalid` | Enter a whole number of 1 or more. | 請輸入 1 以上的整數。 |
| `defaultCategory` | Category | 分類 |
| `defaultCategoryInvalid` | Enter 1 to 80 characters. | 請輸入 1 到 80 個字元。 |
| `defaultsHint` | Challenges you create from a template from now on get these points and this category. Existing challenges are not affected. | 之後從範本建立的題目會使用這裡的分數與分類，已經建立的題目不受影響。 |
| `defaultsSaved`（改寫） | Saved. Challenges you create from now on use these defaults. | 已儲存，之後建立的題目會使用這些預設值。 |
| `errors.invalid_value` | Points must be a whole number of 1 or more. | 分數必須是 1 以上的整數。 |
| `errors.invalid_category` | The category must be 1 to 80 characters. | 分類必須是 1 到 80 個字元。 |

- [ ] **Step 4: 更新出題說明（中英文）**

- en，「The settings page」裡第二個面板那段的前兩句換成：`The second panel, "Challenge defaults", sets what challenges created from a template from now on get: the "Flag prefix" their flags start with (default \`CTF\`), the "Points" (default 10) and the "Category" (default \`Lab\`), the \`tcp\` template included. Challenges that already exist keep their values; change them one by one on each challenge's edit page.` 該段其餘句子不動。
- zh-TW，對應的前兩句換成：`第二個面板「題目預設值」設定之後從範本建立的題目會得到的值，包括 flag 開頭的 flag prefix（預設 \`CTF\`）、分數（預設 10）與分類（預設 \`Lab\`），\`tcp\` 範本也一樣。已經建立的題目維持原本的值，要在各題的編輯頁個別修改。` 其餘不動。
- 範本表格的 `tcp` 列：en 拿掉 `, category Pwn`，zh-TW 拿掉 `，分類為 Pwn`。

- [ ] **Step 5: 執行檢查**

Run: `sh <scratchpad>/vmtest.sh frontend` 與 `python tests/docs-check.py`
Expected: `docker build rc=0`（含 node 測試與 next build），`docs check: OK`。

- [ ] **Step 6: Commit**

```bash
git add frontend/ docs/en/authoring.md docs/zh-TW/authoring.md
git commit -m "feat(web): default points and category on the settings page"
```

### Task 3: VM 驗收（controller 執行）

- [ ] 在 VM 上原地升級（只有 controller 執行 `install.sh`），確認沒有重新產生密碼。
- [ ] 完整 e2e：`test_multi_template_publish` 要求等候上限大於 0，而使用者把 VM 設成 0，所以跑之前暫時改成 30，跑完改回 0。
- [ ] 用瀏覽器檢查設定頁：一開始顯示 10 與 `Lab`。改成別的值後存檔，從 `tcp` 範本建立題目，編輯頁顯示新的分數與分類。最後把設定改回 10 與 `Lab`，刪掉測試題目。
