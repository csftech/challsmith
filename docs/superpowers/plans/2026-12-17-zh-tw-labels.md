# zh-TW 介面與文件改用 container、branch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** zh-TW 的 web 介面與文件不再寫「容器」「分支」，改成 container、branch。

**Architecture:** 只改 `frontend/messages/zh-TW.json` 與 `docs/zh-TW/` 的 Markdown。句子照台灣的寫法重新順過，標題改了就同步更新指向它的錨點連結。英文介面與英文文件不動。

**Tech Stack:** next-intl 的訊息檔（JSON）、Markdown。

**Spec:** 沒有獨立的 spec。使用者 12/15 要求這兩個詞在介面上寫英文，文件裡引用到這些標籤的地方一起改；12/17 決定以 subagent-driven 執行，測試通過後直接開 PR 並合併。zh-TW 文件裡其他段落的「容器」也一併改成 container，全文才一致。

## Global Constraints

- 不參考、不重用 PR #38（5a0cd66、4522039）或 `feat/server-edition` 的任何程式碼與文件。
- 只改用詞，不改意思，不改英文檔案，也不改 `docs/superpowers/` 裡的歷史文件。
- 中文與英文、數字之間加半形空格，全形標點與英文之間不加空格。技術詞保留英文（container、branch、image、instance、push 等），介面標籤比照同區既有寫法用小寫（例如 `slug`、`push`）。
- 測試只透過 scratchpad 的 `vmtest.sh` 在 Ubuntu dev VM 執行，不讀 `.env`。

## Review Focus

1. 改名的標題（例如「等候容器 healthy」）的錨點，所有指向它的連結都跟著改，沒有斷掉的連結。
2. 改完的句子讀起來是自然的台灣中文，不是硬換字（例如「多容器題目」→「多 container 題目」，「Docker 容器」→「Docker container」）。
3. 介面上的「branch」標籤與錯誤訊息，和文件引用的文字一致。

---

### Task 1: 介面字串與 zh-TW 文件

**Files:**
- Modify: `frontend/messages/zh-TW.json`（`settings.waitSeconds`、`settings.waitSecondsHint`、`errors.invalid_field`、`sync.field.branch`）
- Modify: `docs/zh-TW/authoring.md`、`development.md`、`install.md`、`security.md`、`sync.md`、`troubleshooting.md`

**Interfaces:** 無。

- [ ] **Step 1: 改介面字串**

`settings.waitSeconds` → `等候 container healthy 的上限（秒）`；`settings.waitSecondsHint` 的「容器」→「container」；`errors.invalid_field` → `branch 或目錄名稱不正確。`；`sync.field.branch` → `branch`。

- [ ] **Step 2: 改 zh-TW 文件**

把 `docs/zh-TW/` 每一處「容器」「分支」改成 container、branch，句子照台灣的寫法順過。文件引用介面標籤的地方（例如 authoring.md 的「等候容器 healthy 的上限（秒）」、sync.md 的欄位清單）要和 Step 1 的新字串一字不差。

標題「等候容器 healthy」與「題目容器連得到的範圍」改名後，更新所有指向它們的錨點連結（目前有 `authoring.md` 的兩處與 `troubleshooting.md` 的一處 `#等候容器-healthy`）。

- [ ] **Step 3: 驗證**

Run: `git grep -n -e 容器 -e 分支 -- frontend/messages docs/zh-TW README_ZH-TW.md infra/ctfd`
Expected: 沒有任何結果。

Run: `python tests/docs-check.py`
Expected: OK。

Run: `sh vmtest.sh frontend`
Expected: docker build rc=0（typecheck、node 測試與 next build 都通過）。

- [ ] **Step 4: Commit**

```bash
git add frontend/messages/zh-TW.json docs/zh-TW
git commit -m "fix(i18n): write container and branch in the zh-TW UI and docs"
```
