# 範本 build 改善 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `nginx-php-db` 範本的 php image 在發佈提供 Nexus 時，從 Nexus 安裝 PHP 擴充需要的 build 工具；`node-nextjs` 範本的 image 不再留下 npm 的快取與 log。

**Architecture:** 兩個範本的 Dockerfile 各改 npm、apk 的安裝步驟，沿用 `tcp`、`nginx-php-mongo` 範本既有的 `nexus_apk` 寫法。templates smoke 加兩項檢查，authoring 文件（en、zh-TW）的 npm 範例與 `nginx-php-db` 說明一起更新。

**Tech Stack:** Dockerfile（BuildKit secret 與 tmpfs mount）、POSIX sh（`tests/templates-smoke.sh`）、Markdown 文件。

**Spec:** 沒有獨立的 spec。需求來自使用者：12/15 要求 `nginx-php-db` 的 php image 補上 Nexus 的 mount（build 時直接連 Alpine 官方 CDN，下載 27 個套件很慢）；12/16 同意處理 `node-nextjs` image 留下的 npm 快取（`/root/.npm` 約 85 MiB，裡面的索引與 log 寫著套件來源的位址，用 Nexus 時就是 Nexus 的網址）。12/17 決定以 subagent-driven 執行，測試通過後直接開 PR 並合併。

## Global Constraints

- 不參考、不重用 PR #38（5a0cd66、4522039）或 `feat/server-edition` 的任何程式碼與文件。
- Nexus 的帳密只能經由 BuildKit secret 進入 `RUN`，不能進入任何 layer、`/etc/apk/repositories`、apk 的 cache 或 `/var/log/apk.log`（apk 指令要帶 `--no-logfile`，`backend/tests/test_nexus.py::test_apk_nexus_lines_skip_the_logfile` 會檢查）。
- secret 是空的（沒有設定 Nexus）時，build 照原本的方式連官方來源，結果與現在相同。
- 程式碼以人為本：不寫難讀的一行式，註解只寫程式碼表達不出來的原因。
- 文件 en 與 zh-TW 同步修改。zh-TW 用台灣用語，container、branch、image 等技術詞保留英文，不寫「容器」「分支」。
- 測試只透過 scratchpad 的 `vmtest.sh` 在 Ubuntu dev VM 執行，不讀 `.env`，不在 VM 上安裝、解除安裝或清理。

## Review Focus

1. 沒有 Nexus 的一般發佈：`nginx-php-db` 照樣 build 成功，php image 裡沒有留下 gcc 等 build 工具（與現在相同）。
2. Nexus 網址帶帳密時：帳密不出現在 php image 的任何 layer，包括 `/var/log/apk.log`、`/etc/apk/`、`/lib/apk/db/`。
3. `node-nextjs` 的 instance 執行 `npm start` 照常運作（tmpfs 只在 build 的那一步存在）。
4. 出題者照文件的 npm 範例寫自己的 Dockerfile，image 裡同樣不會留下快取。
5. 用舊版範本建立的既有題目不受影響，文件說明要怎麼改才會用 Nexus。

---

### Task 1: 兩個範本的 Dockerfile、smoke 檢查與文件

**Files:**
- Modify: `backend/templates/nginx-php-db/php/Dockerfile`
- Modify: `backend/templates/node-nextjs/app/Dockerfile`
- Modify: `tests/templates-smoke.sh`
- Modify: `docs/en/authoring.md`、`docs/zh-TW/authoring.md`

**Interfaces:**
- Consumes：發佈與 smoke 都會提供的 build secret `nexus_apk`（apk 套件庫的根網址，可能內含帳密，結尾沒有換行，沒設定時是空檔案）與 `npmrc`。
- Produces：無，後面沒有 task 依賴。

- [ ] **Step 1: 先寫失敗的 smoke 檢查**

在 `tests/templates-smoke.sh` 加兩項檢查，寫法比照既有的 `ok`、`bad` 行：

- `node-nextjs image has no npm cache`：放在 php、python-flask、node-nextjs 那個迴圈之後，用 `--entrypoint sh` 執行 `cs-smoke-node-nextjs-app:$sfx`，確認 `/root/.npm` 不存在。
- `nginx-php-db php image has no build tools`：放在 nginx-php-db 區塊的 build 成功分支裡，用 `--entrypoint sh` 執行 `cs-smoke-nginx-php-db-php:$sfx`，確認找不到 `gcc`。

Run: `sh vmtest.sh smoke`
Expected: `FAIL node-nextjs image has no npm cache`；`PASS nginx-php-db php image has no build tools`（`docker-php-ext-install` 現在會自己移除 build 工具，這項檢查是保護 Step 2 的新寫法）。

- [ ] **Step 2: `nginx-php-db` 的 php Dockerfile 改用 Nexus**

`docker-php-ext-install` 只在 build 工具（`$PHPIZE_DEPS`，虛擬套件名稱 `.phpize-deps`）還沒安裝時才自己用 apk 安裝，而且只移除它自己裝的。所以在同一個 `RUN` 裡依序：

1. 用 `tcp` 範本的 `nexus_apk` 寫法安裝 `--virtual .phpize-deps $PHPIZE_DEPS`（同樣的 `if`、`--no-cache`、`--no-logfile`、`--repositories-file /dev/null`、`-X …/main -X …/community`）。
2. `docker-php-ext-install pdo_mysql mysqli`。
3. `apk del --no-network .phpize-deps`。
4. 原本寫 `zz-env.conf` 的 `printf`。

`fi` 之後用 `&&` 串接，安裝失敗時 build 就失敗。註解寫一行原因：先裝好 `.phpize-deps`，`docker-php-ext-install` 才不會自己連官方來源。

- [ ] **Step 3: `node-nextjs` 的 Dockerfile 不留下 npm 快取**

兩個 npm 的 `RUN`（帶 `npmrc` secret 的 `npm ci`，以及 `npm run build`）都加上 `--mount=type=tmpfs,target=/root/.npm`，npm 的快取與 log 就只存在於那一步，不會進入 layer。註解寫一行原因：留在 image 裡約 85 MiB，而且快取與 log 會寫出套件來源的位址。

- [ ] **Step 4: 驗證**

Run: `sh vmtest.sh smoke`
Expected: 最後是 ALL PASS，包括 Step 1 的兩項檢查。

Run: `sh vmtest.sh backend`
Expected: 全部 passed（`test_apk_nexus_lines_skip_the_logfile` 這次會涵蓋三個 Dockerfile）。

- [ ] **Step 5: 文件（`docs/en/authoring.md` 與 `docs/zh-TW/authoring.md`）**

- 「Using Nexus in your own Dockerfile」的 npm 範例加上同樣的 tmpfs mount，並在範例的註解說明它讓 npm 的快取與 log 不留在 image 裡。
- 「Notes on `nginx-php-db`」加一點：php image 用 `docker-php-ext-install` 安裝 PHP 擴充，設定 Nexus 時它需要的 build 工具從 Nexus 下載。用舊版範本建立的題目會繼續從官方來源下載，把它 php Dockerfile 的第一個 `RUN` 換成新範本的寫法即可。

Run: `python tests/docs-check.py`
Expected: OK。

- [ ] **Step 6: Commit**

```bash
git add backend/templates/nginx-php-db/php/Dockerfile backend/templates/node-nextjs/app/Dockerfile tests/templates-smoke.sh docs/en/authoring.md docs/zh-TW/authoring.md
git commit -m "fix(templates): nginx-php-db builds through Nexus, node-nextjs keeps no npm cache"
```

### Task 2（controller）：在 Ubuntu dev VM 用假 Nexus 驗證

在 Ubuntu dev VM 執行 scratchpad 的假 Nexus（`fake-nexus/fake_nexus.py`，Basic auth，轉送到官方來源），以假帳密設定 `NEXUS_APK_URL`、`NEXUS_NPM_URL` 與 `NEXUS_CREDENTIALS`，跑一次 templates smoke。

Expected：

- smoke 最後是 ALL PASS。
- 假 Nexus 的紀錄裡有 php build 工具（例如 `gcc`、`autoconf`）的 apk 請求與 `next` 的 npm 請求，而且都帶著正確的登入。
- `nginx-php-db` php 與 `node-nextjs` 兩個 image 的每一個 layer 都找不到假密碼（原文、URL 編碼、Basic auth 三種形式都是 0）。
