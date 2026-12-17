# proxy 設定改用 secret 檔案 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 公司 proxy 的網址（可能內含帳密）改以檔案與 BuildKit secret 提供：CTFd plugin 的 `git clone` 用 build secret 取得 proxy，不再用 build 參數；api 用到 proxy 時從 secrets 資料夾的檔案讀取，不再放在 container 的環境變數。

**Architecture:** 沿用專案既有的兩個機制，不新增做法。CTFd 的 build 用 `install.sh` 第 9 步的 build secret 暫存資料夾（compose 的 `${NEXUS_SECRETS_DIR:-./nexus-empty}`），與 Nexus 的 build secret 相同。api 用既有的 `/etc/challsmith/secrets` 掛載（container 內是 `/run/challsmith-secrets`），用到時才讀檔，與 `nexus.credentials` 相同。

**Tech Stack:** POSIX sh（`install.sh`、`infra/install/lib.sh`、`finalize.sh`）、Docker Compose、Dockerfile（BuildKit secret）、Python（`backend/app/core/config.py`）。

**Spec:** 沒有獨立的 spec。使用者 2026-12-17 決定 CLONE_* 改用 mount secret，api 的 `UPSTREAM_*_PROXY` 在同一個 PR 改成掛載的檔案；測試通過後 push 並開 PR，由使用者審核合併。

## Global Constraints

- 不參考、不重用 PR #38（5a0cd66、4522039）或 `feat/server-edition` 的任何程式碼與文件。
- proxy 網址只能以檔案或 BuildKit secret 傳遞，不能出現在 build 參數、container 的環境變數、指令列或任何 log。
- 沒有設定 proxy 時，行為與現在相同（檔案是空的或不存在，視為沒有 proxy）。
- `GIT_SSL_NO_VERIFY` 不是秘密，維持現在的傳法（CTFd 的 build 參數、api 的 `UPSTREAM_GIT_SSL_NO_VERIFY`）。
- 題目 build 的 proxy secret（`https_proxy`、`no_proxy`、`git_ssl_no_verify`，帶帳密的 proxy 不給）規則不變。
- 程式碼以人為本：不寫難讀的一行式，註解只寫程式碼表達不出來的原因。
- 文件 en 與 zh-TW 同步修改，zh-TW 用台灣用語，技術詞保留英文，不寫「容器」「分支」。
- 會刪除、截斷或填滿磁碟的腳本與它們的測試只能在 VM 或 throwaway container 執行。subagent 只用 scratchpad 的 `vmtest.sh`，不讀 `.env`，不在 VM 上安裝、解除安裝、清理或 finalize。

## Review Focus

1. 公司 proxy 需要登入時，CTFd plugin 的 `git clone` 照樣經過 proxy 成功。
2. 改了 `challsmith.env` 的 proxy 再重跑 `install.sh`，api 不必重建就用新的值；Alpine 的 `finalize.sh` 刪掉檔案後，api 就不再用 proxy。
3. proxy 網址含特殊字元（`$`、`%`、`@`、引號、空白）時，檔案內容與原值一字不差。
4. 沒有設定 proxy 的安裝（大多數情況）照常完成，CTFd 的 build 與 api 都不受影響。
5. 手動執行 `docker compose up --build`（沒有經過 `install.sh`）時，CTFd 照樣能 build（空的 secret 檔，不經 proxy）。

---

### Task 1: CTFd 的 build 用 secret 取得 proxy

**Files:**
- Modify: `infra/ctfd/Dockerfile`（plugin stage）
- Modify: `infra/compose.yaml`（ctfd 的 build，以及最下方的 `secrets`）
- Create: `infra/nexus-empty/clone_https_proxy`、`infra/nexus-empty/clone_no_proxy`（空檔案）
- Modify: `infra/install/lib.sh`、`install.sh`
- Test: `tests/install-lib-test.sh`
- Modify: `docs/en/install.md`、`docs/zh-TW/install.md`

**Interfaces:**
- Produces：`write_secret <file> <value>`（`infra/install/lib.sh`）：寫一個只有擁有者能讀寫（600）的檔案，內容就是 value，不加換行。Task 2 也用它。

- [ ] **Step 1: 先寫失敗的測試**

`tests/install-lib-test.sh` 加 `write_secret` 的檢查：權限是 600；含 `$`、`%`、`@`、單引號、雙引號、空白的值寫出後一字不差，結尾沒有換行；空字串寫出空檔案。

Run: `sh vmtest.sh shell`
Expected: FAIL（`write_secret` 還不存在）。

- [ ] **Step 2: 實作 `write_secret` 並接上 CTFd 的 build**

- `infra/install/lib.sh` 加 `write_secret`：在 subshell 裡 `umask 077` 再 `printf '%s'`。
- `install.sh` 第 9 步產生 Nexus build secret 之後、`chown` 那一行之前，寫入 `clone_https_proxy`（`$HTTPS_PROXY`）與 `clone_no_proxy`（`$NO_PROXY`）。這兩個值與原本 compose 傳給 `CLONE_HTTPS_PROXY`、`CLONE_NO_PROXY` 的相同，都來自 `challsmith.env`。
- `infra/compose.yaml`：ctfd 的 build 移除 `CLONE_HTTP_PROXY`、`CLONE_HTTPS_PROXY`、`CLONE_NO_PROXY`，只留 `GIT_SSL_NO_VERIFY`；`secrets` 加上 `clone_https_proxy`、`clone_no_proxy`。最下方的 `secrets` 用和 Nexus 相同的 `${NEXUS_SECRETS_DIR:-./nexus-empty}/<名稱>` 定義這兩個，並把那段註解改成也涵蓋 proxy。
- `infra/ctfd/Dockerfile` plugin stage：`git clone` 的 `RUN` 加上 `--mount=type=secret,id=clone_https_proxy,env=https_proxy,required=false` 與 `--mount=type=secret,id=clone_no_proxy,env=no_proxy,required=false`，移除 `CLONE_*` 的 `ARG`、指令列上的 proxy 變數與相關說明；`GIT_SSL_NO_VERIFY` 的處理不變。clone 的是 https 網址，只需要 `https_proxy`。註解寫一行原因：secret 只在這一步存在，不會出現在 build 參數與 build 紀錄。

- [ ] **Step 3: 驗證**

Run: `sh vmtest.sh shell`
Expected: shell checks: PASS（包括 Step 1 的檢查）。

Run: `sh vmtest.sh compose`
Expected: 通過，兩種系統的設定都正常。

- [ ] **Step 4: 文件**

`docs/en/install.md` 與 `docs/zh-TW/install.md` 提到 `CLONE_*` 的地方，改成 CTFd plugin 的 `git clone` 經由 build secret 取得 proxy。

Run: `python tests/docs-check.py`
Expected: OK。

- [ ] **Step 5: Commit**

```bash
git commit -m "fix(ctfd): give the plugin clone the proxy as build secrets"
```

### Task 2: api 從檔案讀取 proxy

**Files:**
- Modify: `backend/app/core/config.py`
- Modify: `infra/compose.yaml`（api 的 environment）
- Modify: `install.sh`、`finalize.sh`
- Test: `backend/tests/test_config.py`（沒有就新增），以及改寫用 `dataclasses.replace` 設定 `upstream_*` 的測試（`test_publish.py`、`test_scenarios.py`、`test_sync.py`、`test_cleanup.py`）
- Modify: `docs/en/install.md`、`docs/zh-TW/install.md`、`docs/en/release.md`、`docs/zh-TW/release.md`、`docs/en/security.md`、`docs/zh-TW/security.md`

**Interfaces:**
- Consumes：Task 1 的 `write_secret`。
- 檔案：`/etc/challsmith/secrets/upstream_http_proxy`、`upstream_https_proxy`、`upstream_no_proxy`（root、600，內容是值本身，不加換行）。api 讀 `<secrets_dir>/` 下的同名檔案。

- [ ] **Step 1: 先寫失敗的測試**

`Settings.upstream_http_proxy`、`upstream_https_proxy`、`upstream_no_proxy` 改由 `secrets_dir` 下的同名檔案提供：檔案不存在時是空字串；內容去掉前後的空白（包括手動編輯時多出的換行）後回傳；檔案改了之後，同一個 `Settings` 讀到新值，不能在啟動時快取。`proxy_env` 照舊回傳這三個值。

Run: `sh vmtest.sh backend`
Expected: 新測試 FAIL。

- [ ] **Step 2: 實作**

- `config.py`：這三個欄位改成 property，每次用到時讀 `secrets_dir` 下的檔案，呼叫端不必改。
- 原本用 `dataclasses.replace(..., upstream_https_proxy=...)` 的測試，改成把值寫進暫存的 secrets 資料夾，再替換 `secrets_dir`。可以加一個共用的小 fixture。
- `infra/compose.yaml`：api 的 environment 移除 `UPSTREAM_HTTP_PROXY`、`UPSTREAM_HTTPS_PROXY`、`UPSTREAM_NO_PROXY`，保留 `UPSTREAM_GIT_SSL_NO_VERIFY`，註解改成說明 proxy 由 secrets 資料夾的檔案提供。
- `install.sh`：在 `/etc/challsmith/secrets` 建立之後，用 `write_secret` 依 `challsmith.env` 的 `HTTP_PROXY`、`HTTPS_PROXY`、`NO_PROXY` 寫入三個 `upstream_*` 檔案。沒有設定 proxy 時寫出空檔案。
- `finalize.sh` 第 2 步：刪除這三個檔案，放在重建 api 之前。

- [ ] **Step 3: 驗證**

Run: `sh vmtest.sh backend`
Expected: 全部 passed。

Run: `sh vmtest.sh shell` 與 `sh vmtest.sh compose`
Expected: 都通過。

- [ ] **Step 4: 文件**

- `install.md`（en、zh-TW）提到 `UPSTREAM_*` 的地方，改成 api 從 `/etc/challsmith/secrets` 的檔案讀 proxy，由 `install.sh` 依 `challsmith.env` 寫入。
- `release.md`（en、zh-TW）說明 finalize 第 2 步的地方，以及 `security.md`（en、zh-TW）列出交付前清掉的 proxy 設定的地方，補上這些檔案。

Run: `python tests/docs-check.py`
Expected: OK。

- [ ] **Step 5: Commit**

```bash
git commit -m "fix(api): read the proxy from the secrets folder, not the environment"
```

### Task 3（controller）：VM 驗收

Ubuntu dev VM：

- 在原地安裝這個 branch，不設定 proxy。Expected：安裝成功，CTFd 與 api 照常運作，api container 的環境變數裡沒有 `UPSTREAM_*_PROXY`。
- 用需要登入的測試 proxy（假帳密）：以 build secret 重新 build CTFd 的 image，並把三個 `upstream_*` 檔案指向它，再執行一次 Git 同步。Expected：plugin 的 clone 與 Git 同步都經過 proxy，而且登入正確；api 不必重建就用新的值。結束後把檔案改回空的。

AlpineLVM（還原 `clean-alpine-3.25.1`，用帶假帳密的測試 proxy、假的 `nexus.credentials` 與需要登入的 Git 來源）：

- 安裝、重開機、release、finalize。
- Expected：每一步都成功；finalize 後掃描整顆磁碟，找不到假的 proxy 帳密。
