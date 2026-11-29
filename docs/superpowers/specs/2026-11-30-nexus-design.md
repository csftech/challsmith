# 公司 Nexus 套件來源設計文件

日期：2026-11-30

## 1. 目的

公司網路內，Dockerfile 的 `RUN` 步驟連不到外部套件來源，公司改以 Nexus 代理 OSS 套件（alpine apk、PyPI、npm、Go proxy 與 sumdb）。Nexus 必須以 HTTP basic 認證存取，網址形式為 `https://<帳號>:<密碼>@nexus...`。

這次要讓所有 build 在設定了 Nexus 時改走 Nexus，而且帳密不能被包進任何 image，也不能留在匯出給新人的 vmdk 裡。公司外測試時不設定 Nexus，行為與現在完全相同。

## 2. 目標與非目標

### 目標

- 每一種 Nexus 來源各自選填，有填就用，沒填就直接連官方來源。
- Nexus 帳密只在 build 的那一行 `RUN` 存在（BuildKit secret mount），不出現在 image layer、`docker history`、build arg 或 `challsmith.env` 中。
- 同一份 Dockerfile 在有、無 Nexus 時都能 build。
- 範本預先寫好 Nexus 的用法，讓出題者熟悉公司環境的寫法。
- 發佈前清理會刪除 Nexus 帳密，匯出的 vmdk 不含帳密。
- `infra/ctfd/Dockerfile` 的 `git clone` 可以走公司 proxy，並可設定略過 TLS 憑證檢查。

### 非目標

- web app「Git 同步」功能的 git（在 api 容器中執行）維持現狀，不帶 proxy。
- 拉 image（dockerd、BuildKit 解析 `FROM`）的 proxy 問題不在這次範圍內。
- 主機上以 `curl` 下載的 pulumi plugin、oras、Burp 不改程式，它們的網址本來就能在 `challsmith.env` 設定，可直接指向 Nexus raw 倉庫。
- 不處理出題者自己寫、但沒有加上 secret mount 的 `RUN` 指令。這類指令在公司內會照樣失敗，由範本示範正確寫法。

### 反目標

- 帳密出現在任何 image、log、build arg、`docker inspect` 的 image 設定，或 vmdk 裡。
- 沒設定 Nexus 時，build 的行為或結果與現在不同。
- 題目容器或服務容器因此繼承公司 proxy。

## 3. 涵蓋範圍（使用者已確認全部改走 Nexus）

| # | 位置 | 下載內容 | Nexus 類型 | 何時 build |
|---|---|---|---|---|
| 1 | `backend/Dockerfile` | `apk add git docker-cli docker-cli-buildx` | apk | `install.sh` |
| 2 | `backend/Dockerfile` | `pip install`（兩份 requirements） | PyPI | `install.sh` |
| 3 | `frontend/Dockerfile` | `npm ci` | npm | `install.sh` |
| 4 | `infra/ctfd/Dockerfile` | `git clone github.com/ctfer-io/ctfd-chall-manager` | 不走 Nexus，走 proxy（見第 6 節） | `install.sh` |
| 5 | `infra/ctfd/Dockerfile` | plugin 的 `pip install` | PyPI | `install.sh` |
| 6 | scenario 建置（`infra/scenarios/push.sh`，`golang` 容器內 `go build`） | Go modules | Go proxy、sumdb | `install.sh` |
| 7 | 範本 `node-nextjs` | `npm ci` | npm | 發佈題目 |
| 8 | 範本 `python-flask` | `pip install` | PyPI | 發佈題目 |
| 9 | 範本 `tcp` | `apk add socat` | apk | 發佈題目 |
| 10 | 出題者自己寫的 Dockerfile | 依內容 | 依內容（只要照範本寫法掛上 secret） | 發佈題目 |
| 11 | `tests/e2e/run.sh`（開發用） | `pip install` | PyPI | 端對端測試 |

題目常用的 base image（例如 `csftech/php-ext`）在另一個 repo 由 GitHub Actions 於公司外建置，不在這次範圍內。

不需下載的 Dockerfile：範本 `php`、`nginx-php-db/web`；範本 `nginx-php-db/php` 與 e2e fixtures 的 `docker-php-ext-install` 使用映像檔內建原始碼編譯，不連外網。

## 4. 設定

### 4.1 `challsmith.env`（網址，不含帳密，全部選填）

| 變數 | 範例 | 用途 |
|---|---|---|
| `NEXUS_APK_URL` | `https://nexus.example/repository/alpine` | alpine 套件倉庫的根網址，底下是 `v<版本>/main`、`v<版本>/community` |
| `NEXUS_PYPI_URL` | `https://nexus.example/repository/pypi/simple` | pip index |
| `NEXUS_NPM_URL` | `https://nexus.example/repository/npm/` | npm registry |
| `NEXUS_GOPROXY` | `https://nexus.example/repository/go/` | Go module proxy |
| `NEXUS_GOSUMDB` | `sum.golang.org https://nexus.example/repository/gosum/` | Go checksum database（`GOSUMDB` 的「名稱 網址」格式） |
| `GIT_SSL_NO_VERIFY` | `true` | 僅供第 4 項 `git clone` 使用，略過 TLS 憑證檢查 |

既有的 `GOPROXY`、`GOSUMDB` 保留相容：`NEXUS_GOPROXY`／`NEXUS_GOSUMDB` 有值時優先，否則沿用舊變數。

### 4.2 帳密

- 使用者在 repo 根目錄建立 `nexus.credentials`（加入 `.gitignore` 與 `.dockerignore`），內容兩行 `NEXUS_USER=`、`NEXUS_PASSWORD=`。範例檔 `nexus.credentials.example`。
- `install.sh` 把它複製到主機的 `/etc/challsmith/secrets/nexus.credentials`（`root:root`、目錄 `0700`、檔案 `0600`），之後不再從 repo 讀取。`install.sh` 的整包 rsync 必須排除 `nexus.credentials`，它不能出現在 `/opt/challsmith`。
- 沒有這個檔案時，所有 Nexus 網址照原樣使用（適用於不需要認證的 Nexus）。
- 帳密在組進網址前要做 URL 編碼（特殊字元如 `@`、`:`、`/`）。

### 4.3 由網址與帳密產生的 build secret

在 build 之前，於只有 root（或 api 容器內的程式）能讀的暫存位置產生下列檔案，build 結束後刪除。某一種來源沒設定時，就不產生對應的 secret。

| secret id | 內容 | Dockerfile 的使用方式 |
|---|---|---|
| `nexus_apk` | 帶帳密的 apk 根網址（一行文字） | `env=NEXUS_APK` 掛成環境變數，由 `RUN` 依 `/etc/alpine-release` 的主次版本組出 `main`、`community` 網址，以 `apk add --no-logfile --repositories-file /dev/null -X <main> -X <community>` 安裝，不寫入 `/etc/apk/repositories`，也不寫入 apk 3 的 `/var/log/apk.log`（它會記下含帳密的指令行） |
| `pip_conf` | `[global]\nindex-url = <帶帳密的網址>`（http 網址另加 `trusted-host`，否則 pip 會忽略它） | 掛在預設的 `/run/secrets/pip_conf`，同一行以 `PIP_CONFIG_FILE=/run/secrets/pip_conf pip install ...` 指定 |
| `npmrc` | `registry=<網址>` 加上 `//<主機與路徑>/:_auth=<base64(帳號:密碼)>`（npm 不會把網址裡的帳密用在 tarball） | 掛在 `/run/secrets/npmrc`，同一行以 `NPM_CONFIG_USERCONFIG=/run/secrets/npmrc npm ci` 指定 |
| `go_netrc` | netrc 格式：`machine <Nexus 主機[:連接埠]> login <帳號> password <密碼>`（Go 只在 https 送出帳密，比對含連接埠） | Go 的帳密改用 netrc 提供，不嵌進網址：`NETRC=/run/secrets/go_netrc`，`GOPROXY`、`GOSUMDB` 只放不含帳密的 Nexus 網址 |

所有 mount 都加 `required=false` 與 `mode=0444`，因此 `RUN` 不論以哪個使用者執行都讀得到，也不依賴使用者的家目錄。沒有提供 secret 時檔案不存在，pip、npm 會忽略不存在的設定檔，指令沿用映像檔預設的官方來源（實作時需實際驗證這一點）。apk 的寫法需在 `NEXUS_APK` 為空時改用一般的 `apk add`。（設計者的決定）

`push.sh` 的 `go build` 容器同理：掛入 netrc 檔並設 `NETRC`，`GOPROXY`、`GOSUMDB` 以不含帳密的網址傳入。

這種寫法讓帳密只在該行 `RUN` 執行期間存在。apk 以 `-X` 傳遞網址，帳密會短暫出現在 build 容器的程序參數中，但不會寫入 layer，這是可接受的。

## 5. 兩條 build 路徑

### 5.1 `install.sh`（compose 建置與 scenario）

- `infra/compose.yaml` 的 ctfd、api、web 三個 service 加上 `build.secrets`，對應 compose 頂層的 `secrets:`（file 來源）。
- `install.sh` 以 root 執行，但 compose 是以 `aps` 身分執行（`sudo -u aps`），compose CLI 也以 `aps` 讀取 secret 檔。因此 `install.sh` 在 build 前建立一個暫存目錄（例如 `mktemp -d` 於 `/run` 底下，擁有者 `aps`、權限 `0700`），把 secret 檔寫在裡面，並以 `trap` 確保 build 結束或失敗時都會刪除。`aps` 本來就在 docker group，等同可以控制主機，讓它暫時讀到帳密不擴大權限範圍。（設計者的決定）
- 沒設定 Nexus 時產生空的 secret 檔，讓 compose 設定固定不變；之後 `aps` 手動執行 `docker compose up --build` 而沒有 secret 檔時，compose 會報檔案不存在，README 註明要用 `install.sh` 重建。（設計者的決定）
- `install.sh` 每次執行都重新產生並刪除 secret；`nexus.credentials` 缺少任一個欄位時，`install.sh` 直接停止並說明哪一欄有問題。
- `install.sh` 開頭確認 `docker buildx` 可用（`--secret` 需要 BuildKit），不可用時停止。
- scenario 建置（`push.sh`）不是 Dockerfile，而是 `docker run golang ... go build`，比照第 4.3 節的 netrc 做法，此容器跑完即刪除。
- 拿掉 `compose.yaml` 與 `frontend/Dockerfile` 中傳給 `RUN` 的 proxy build arg（`HTTP_PROXY` 等），以及 `push.sh` 傳給 `go build` 容器的 proxy。例外是第 6 節的 git。

### 5.2 web app 發佈題目

- api 容器要能讀到網址與帳密才能產生 secret：
  - 網址：以環境變數傳入 api 容器（compose 的 `environment`）。
  - 帳密：把主機的 `/etc/challsmith/secrets/` 目錄掛進 api 容器（例如 `/run/challsmith-secrets`）。因為網頁上的發佈前清理也要能刪除它，所以這個掛載要可寫。api 容器以 root 執行（`backend/Dockerfile` 沒有 `USER`），而且已經掛了 docker.sock，等同主機 root，所以掛入這個目錄不擴大權限範圍。帳密只由 api 程式讀取，不放進環境變數。
- `docker_client` 的 build 指令加上 `--secret id=...,src=...`，只帶有產生的 secret。secret 檔放在 api 容器內的暫存目錄，build 結束（不論成功或失敗）就刪除。
- docker build 的輸出會顯示在發佈記錄中，實作需確認帳密不會出現在記錄裡（例如 BuildKit 印出的指令行）。
- **題目 build 不再帶公司 proxy**：目前 api 容器收到 `UPSTREAM_HTTP_PROXY` 等變數，`docker_client` 會把它們轉成每個題目 build 的 `--build-arg`。依使用者「proxy 只在拉 image 時需要」的說明，這些變數、轉換程式與對應測試一併移除，題目 build 的 `RUN` 改走 Nexus 或官方來源。
- 有設定 Nexus 網址但帳密檔不存在時（例如發佈前清理之後），照原網址嘗試（適用不需認證的 Nexus），並在發佈記錄加一行說明「找不到 Nexus 帳密，使用未認證的網址」，讓 401 錯誤容易判斷。（設計者的決定）

## 6. git 與 proxy（第 4 項）

- `infra/ctfd/Dockerfile` 的 plugin stage 繼續以 `git clone` 取得 v0.10.1，它是唯一接收 proxy 的 `RUN`：該 stage 宣告 `HTTP_PROXY`、`HTTPS_PROXY`、`NO_PROXY`（大小寫兩組）與 `GIT_SSL_NO_VERIFY` 的 build arg，由 compose 傳入。
- `GIT_SSL_NO_VERIFY=true` 時 git 略過憑證檢查；未設定時維持正常驗證。
- 這些 arg 只在 plugin stage 宣告，不會進入最終的 ctfd image。

## 7. 範本

- `node-nextjs`、`python-flask`、`tcp` 三個範本的 Dockerfile 改用第 4.3 節的寫法，每個寫法旁加一行註解說明「設定 Nexus 時會走 Nexus，否則走官方來源」。
- README 的出題說明新增一小節：出題者自己的 `RUN apk add`、`pip install`、`npm install`、`go` 指令要怎麼照範本加上 secret mount 才能在公司內使用。

## 8. 發佈前清理

- 清理流程新增一步：刪除 `/etc/challsmith/secrets/nexus.credentials`。網頁上的清理透過 api 容器內的可寫掛載刪除；`cleanup.sh` 走同一個流程。
- 刪除後，`challsmith.env` 裡的 Nexus 網址仍在（不含帳密），之後若要再 build，需重新放入帳密並執行 `install.sh`，或手動放回帳密檔。
- 清理結果顯示這一步做了什麼（已刪除／原本就沒有）。

## 9. 測試

- 單元測試：產生 secret 的函式（各種來源有填、沒填、帳密含特殊字元時的 URL 編碼）；`docker_client` 的 build 指令在有、無 secret 時的參數；清理會刪除帳密檔。
- 公司外（dev VM）：不設定任何 Nexus，`install.sh`、範本冒煙測試與端對端測試全部照常通過，證明預設行為不變。
- 帳密不外洩：在 dev VM 用假的 Nexus 網址與帳密（例如以本機的 HTTP 服務記錄請求），build 一個範本後，以 `docker history --no-trunc` 與 `docker image inspect` 確認帳密不在 image 中，發佈記錄裡也沒有帳密；並確認請求確實送到了假的 Nexus。
- 公司內的實際驗證由使用者進行。

## 10. 留給實作者決定

- secret 暫存檔的確切位置與命名。
- apk 寫法的具體 shell（只要符合第 4.3 節的條件）。
- 沒設定 Nexus 時 compose `secrets` 用空檔案還是條件式產生 compose 設定。
- 假 Nexus 測試服務的實作方式。
