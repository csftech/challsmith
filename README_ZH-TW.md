[English](README.md)

# challsmith

challsmith 是跑在一台 Ubuntu 26.04 VM 上的 CTFd 訓練環境，安裝一次後匯出成 vmdk 發給新人，新人在自己的副本上解 web 題。CTFd 搭配 ctfd-chall-manager plugin，每個題目 instance 都由 chall-manager 在需要時以 Docker container 啟動，並且各自擁有動態 flag。

出題者在 `http://127.0.0.1:3000` 的 web app 裡製作題目：選範本、編輯檔案、發佈，由 app 建置 image 並建立 CTFd 題目（見「出題流程」）。題目仍然可以在 CTFd 管理介面手動建立（見「手動建立題目」）。

## 系統架構

```
Ubuntu 26.04 VM
├─ ops（新人）── 瀏覽器 ──> CTFd 127.0.0.1:8000 ──> 題目 instance VM-IP:<隨機 port>
│                      └──> Burp Suite
└─ aps（docker 群組）
   │  （出題者）瀏覽器 ──> web app 127.0.0.1:3000 ──> api ──> CTFd、registry、docker
   └─ docker compose 專案 challsmith（restart: unless-stopped）
      ├─ ctfd                  CTFd 3.8.9 + ctfd-chall-manager plugin v0.10.1，127.0.0.1:8000
      ├─ ctfd-db / ctfd-redis  mariadb 11 / redis 8-alpine
      ├─ ctfd-setup            一次性，建立 CTFd 管理者與 plugin 設定
      ├─ chall-manager         v0.6.7，掛載 /var/run/docker.sock，不對外發佈 port
      ├─ chall-manager-janitor 每分鐘回收逾時的 instance
      ├─ web                   出題用的 web app（Next.js 16），127.0.0.1:3000，是通往 api 的唯一入口
      ├─ api                   FastAPI 後端，掛載 /var/run/docker.sock，不對外發佈 port
      ├─ app-db                postgres 19-alpine，存放 web app 的題目、session 與設定
      └─ registry              registry 3.1，127.0.0.1:5000，存題目 image 與 scenario
```

平台服務只綁在 127.0.0.1。instance 的 port 預設綁在 0.0.0.0，同一個網段的機器都連得到，可以在設定頁修改監聽位址（見「出題流程」）。另有防火牆擋住 `ops` 連往 container 與 registry（見「安全注意事項」）。題目 image 推到 `localhost:5000`，api 則以 `registry:5000` 把 scenario 推到同一個 registry，chall-manager 以 `registry:5000/...` 拉取兩者。

兩個 scenario 以 Go 撰寫（Go 1.27、pulumi-docker v5.3.0），由 api 以 BuildKit build，並以 OCI artifact 推到 registry，安裝時由 `install.sh` 執行，之後也能按清理頁的重新建置按鈕。按鈕重新建置的是 api image 內的 scenario 原始碼，所以修改 `infra/scenarios` 之後要重新執行 `sudo ./install.sh`：

- `registry:5000/challsmith/scenarios/single:v1` 啟動單一 container。
- `registry:5000/challsmith/scenarios/multi:v1` 在每個 instance 專屬的 Docker network 上啟動多個 container，其中一個是入口服務。

## 安裝

需要一台 Ubuntu 26.04 Desktop VM，能直接或經由公司 proxy 連上網路，並需要 Docker Engine 27 以上（安裝程式會安裝 Docker，引擎版本較舊或沒有 `docker buildx` 時會停止）。

1. 把 repo 複製到 VM，執行 `cp challsmith.env.example challsmith.env` 後編輯。CTFd 管理者的名稱與 email 必填。`CTFD_ADMIN_PASSWORD`、`WEB_ADMIN_PASSWORD`（web app 的密碼，`WEB_ADMIN_USER` 是它的帳號，預設為 `admin`）、`CTFD_SECRET_KEY`、`CTFD_DB_PASSWORD` 與 `APP_DB_PASSWORD`（web app 的 PostgreSQL）留空時會自動產生。產生管理者密碼的那次安裝會在最後印出一次，之後可以用 `sudo grep ADMIN_PASSWORD /opt/challsmith/challsmith.env` 查詢。每次重新執行時，已安裝的值都優先於 repo 裡的 `challsmith.env`，所以要改密碼時，請編輯 `/opt/challsmith/challsmith.env` 再重新執行 `sudo ./install.sh`。web app 以 CTFd 的管理者帳號登入 CTFd。`CM_MANA_TOTAL` 是每位使用者的 mana 上限，預設為 0，代表不限制（見下方說明）。
2. 執行 `sudo ./install.sh`，可以重複執行。它會安裝 Docker、寫入 Docker daemon 的 proxy 設定、建立使用者 `aps`（docker 群組）與 `ops`（已存在的 `ops` 會被移出 docker、sudo、adm 與 lxd 群組）、安裝 `ops` 的防火牆、把 repo 複製到 `/opt/challsmith`（`frontend/` 與 `backend/` 會完全同步，repo 刪掉的檔案在那裡也會刪掉）、啟動 compose 專案、由 api build 並推送 scenario，最後安裝 PortSwigger 最新版的 Burp Suite Desktop，重新執行時 PortSwigger 有新版才會更新，否則略過下載。PortSwigger 下載時不提供 checksum，所以安裝檔不會驗證。第一次開啟時，Burp 會讓使用者選擇 Professional 或 Community，新人選 Community 即可，不需要授權。
3. 設定密碼：`sudo passwd aps` 與 `sudo passwd ops`。
4. 開啟 `http://127.0.0.1:8000`，用管理者帳號登入 CTFd（密碼見步驟 1）。web app 在 `http://127.0.0.1:3000`，帳密是 `WEB_ADMIN_USER` 與 `WEB_ADMIN_PASSWORD`。

預設不限制 mana：`CM_MANA_TOTAL=0` 時 CTFd plugin 會忽略 mana，新人可以同時開任意數量題目的 instance。web app 裡每個題目的 `mana` 欄位（預設 0）只有在 `CM_MANA_TOTAL` 設為正整數時才有作用，此時同一位使用者所有執行中 instance 的 mana 總和不能超過它。既有的安裝是從舊範例複製了 `CM_MANA_TOTAL=5`，請在 `challsmith.env` 改成 `0` 並重新執行 `sudo ./install.sh` 來解除限制。

如果在 CTFd 裡改了管理者密碼，要把 `/opt/challsmith/challsmith.env` 的 `CTFD_ADMIN_PASSWORD` 一併改掉，再重新執行 `sudo ./install.sh`，否則 web app 會連不上 CTFd。在 web app 推出之前安裝的環境，會留下過時的 `/opt/challsmith/api` 目錄，安裝程式不會刪除它，可以自行手動移除。

### 解除安裝

`sudo ./uninstall.sh` 會把 challsmith 從 VM 移除，包括所有 Docker 容器、image、network 與 build cache（範圍是整個 Docker，不只 challsmith 的部分，Docker 還有其他用途的機器請勿執行）、challsmith 的 systemd 服務與 `ops` 防火牆、`/etc/challsmith`（含 Nexus 帳密）以及 `/opt/challsmith`。它會先列出要刪除的項目，輸入 `yes` 才會執行（加 `--yes` 可略過確認）。Docker volume（題目、CTFd 的使用者與解題紀錄、存放 scenario 與題目 image 的 registry）會保留，`/opt/challsmith/challsmith.env` 也會保留，因為裡面自動產生的密碼要跟這些資料對得上，之後再執行 `sudo ./install.sh` 就能接回原本的資料（有使用 Nexus 的話，請先放回 `nexus.credentials`）。加上 `--volumes` 會連這些一起刪除，而且無法復原。Docker 本身、proxy 設定、Burp Suite 與使用者 `aps`、`ops` 都不會動到，腳本最後會列出所有保留的項目。

### 公司網路

主機上的 apt 與 GitHub release 下載會經過公司 proxy，Docker daemon 也透過它拉取 image。啟動 image build 的 docker client（安裝時的 compose、發佈題目時的 web app）同樣會帶 proxy，因為 BuildKit 是透過 client 而不是 daemon 去取得 registry 的登入 token，Docker Hub 的匿名 token 也一樣，build 裡的 `RUN` 步驟則看不到它。除此之外，proxy 只用於 CTFd plugin 的 `git clone`（`CLONE_*` build 參數與 `GIT_SSL_NO_VERIFY`）和 web app 的 Git 同步（`UPSTREAM_*`）。image build 時安裝的套件（apk、pip、npm、Go module）一律不經過 proxy，有設定 Nexus 時從 Nexus 取得（見下文），沒設定時就需要直接連上網際網路，所以在公司網路內請設定 Nexus。請在 `challsmith.env` 設定：

| 設定 | 用途 |
|---|---|
| `HTTP_PROXY`、`HTTPS_PROXY`、`NO_PROXY` | apt、Docker daemon（拉取 image）、image build 的 docker client（取得 registry token）、從 GitHub release 下載 Pulumi plugin、Burp Suite 的下載、CTFd plugin 的 `git clone`，以及 web app 的 Git 同步。`localhost`、`127.0.0.1` 與 `registry` 一律會加進 `NO_PROXY`。 |

由 api build scenario 時使用 `NEXUS_GOPROXY` 與 `NEXUS_GOSUMDB`（見下文），沒有設定時使用官方的 Go proxy。使用 Nexus 時，build scenario 的過程不需要連到 `storage.googleapis.com`（公開的 proxy 會把部分 module 轉址到那裡，Nexus 不會）。build 以 `CGO_ENABLED=0`、`GOOS=linux` 與 `GOTOOLCHAIN=local` 執行，Go 不會下載 toolchain，所以 `go.mod` 比 `golang:1.27-alpine` image 新時，build 會直接失敗。只有在開發用 VM 上（不屬於安裝流程），本機的 `go` 若比 `go.mod` 舊，執行 `go test` 會下載 toolchain，這個下載同樣會連到 `storage.googleapis.com`，請改用下方的 golang 容器。

舊版的 `GOPROXY`、`GOSUMDB`、`DOCKER_REGISTRY_MIRROR`、`ORAS_TARBALL`、`ORAS_CHECKSUMS`、`BURP_VERSION`、`BURP_DOWNLOAD_URL` 與 `BURP_SHA256` 已不再讀取，仍有設定時安裝程式會提出警告。以前用 `DOCKER_REGISTRY_MIRROR` 安裝過的環境，`/etc/docker/daemon.json` 裡會留著 `registry-mirrors`（原始檔案在 `daemon.json.bak`），mirror 已經不存在時請自行移除。

proxy 絕不會傳給本專案的服務容器或題目容器（compose 把所有 proxy 變數設為空值，scenario 也對題目容器做同樣的事），因此題目 instance 無法連到公司 proxy，也不會被導向 proxy。

安裝程式會從 GitHub release 下載 Pulumi docker provider plugin（裝進 chall-manager 的 Pulumi home，也就是 volume `cm-pulumi`），並用旁邊的 checksum 檔驗證（pulumi-docker 只提供 SHA-1）。設好 proxy 變數後，這個下載不需要其他設定。

如果要改用別的來源，把 `PULUMI_DOCKER_PLUGIN` 設成另一個 URL 或本機檔案的絕對路徑。URL 會用同目錄的 checksum 檔驗證。本機檔案則要把 `PULUMI_DOCKER_CHECKSUMS` 設成本機的 checksum 檔，否則會略過驗證並顯示警告。checksum 檔與下載檔來自同一個主機，所以這項檢查只能發現檔案損毀，無法防範主機本身被入侵。

plugin 版本從 `infra/scenarios/go.mod` 讀取（pulumi-docker v5.3.0），自行提供的 plugin 也必須是這個版本。

需要 PECL extension 的 php-fpm base image 不在這裡 build，因為公司內沒有 PECL proxy。請在公司外先包好，再透過公司 proxy 拉取。

### Nexus 套件來源

Docker Hub 的 image 仍然透過 proxy 拉取，但 image build 時安裝的套件（apk、pip、npm、Go module）可以改從公司的 Nexus 取得，不必連官方來源。這些設定都是選填，全部不設定時，build 與以前一樣使用官方來源。

- 在 `challsmith.env` 設定 `NEXUS_APK_URL`、`NEXUS_PYPI_URL`、`NEXUS_NPM_URL`、`NEXUS_GOPROXY`、`NEXUS_GOSUMDB` 其中需要的項目（見 `challsmith.env.example`）。網址不含帳密，`NEXUS_GOPROXY` 與 `NEXUS_GOSUMDB` 也用於 build scenario。
- 帳密放在 `challsmith.env` 旁邊的 `nexus.credentials`（複製 `nexus.credentials.example`），共兩行：`NEXUS_USER=` 與 `NEXUS_PASSWORD=`。Nexus 不需要登入時，不放這個檔案即可。`sudo ./install.sh` 會把它移到 `/etc/challsmith/secrets/nexus.credentials`（目錄 `0700`、檔案 `0600`、擁有者 root），並刪除 repo 裡的那一份，也不會放進 `/opt/challsmith`。repo 裡沒有新檔案時，沿用已存放的那一份。
- `GIT_SSL_NO_VERIFY=true` 會讓 CTFd plugin 的 `git clone` 略過 TLS 憑證檢查，適用於 proxy 使用自簽憑證的環境。
- apk、pip 與 npm 可以使用 http 的 Nexus，但帳密會以明碼在公司網路上傳送。Go 不會拿到帳密，所以 Nexus 裡的 Go proxy 與 checksum 倉庫要允許匿名讀取。憑證由內部 CA 簽發的 Nexus 目前也不支援。
- 公司 proxy 現在只用於拉取 image（daemon，以及 build 的 docker client 取得 registry token）、CTFd plugin 的 `git clone`，以及 web app 自己的 Git 同步（`UPSTREAM_*` 變數）。題目 build 的 `RUN` 步驟不再帶 proxy。

需要 Docker Engine 27 以上，因為 build 是用 BuildKit secret 傳遞帳密。`install.sh` 會檢查版本，也會檢查 `docker buildx` 是否可用。

## 出題流程

在 VM 的瀏覽器開啟 `http://127.0.0.1:3000`，以 `WEB_ADMIN_USER` 與 `WEB_ADMIN_PASSWORD` 登入。

1. 建立：填入 slug（小寫字母、數字與 `-`，最長 48 個字元）、名稱並選一個範本，app 會用範本的檔案建立題目。
2. 編輯：修改題目的設定（分類、標籤、說明、分數、flag、protocol、資源上限、服務）與檔案。檔案放在 `services/<service>/` 底下，沒有設定 `image` 的服務會用它的 `Dockerfile` build。可以直接在瀏覽器編輯檔案，也可以把檔案或 `.zip` 上傳到服務的資料夾。換行符號混用或只有 CR 的檔案，以及不是 UTF-8 的檔案，在編輯器裡是唯讀的，請上傳新檔案來取代。
   多個服務都需要的檔案放在 `shared/`。在需要的服務勾選「共用資料夾」，build 時就會拿到整份 `shared/`（例如 `COPY shared/app/ /app/`）。只有用自己的 `Dockerfile` build 的服務能勾選。可以上傳到服務的資料夾，也可以上傳到共用資料夾。
   服務也可以在執行時掛載另一個服務的資料夾。在編輯頁設定「掛載」，或在 `challenge.yml` 寫 `mount: php:/app`（來源服務、冒號、絕對路徑）。內容只放在來源服務的 image，掛載的服務會在該路徑以唯讀方式看到。只有多容器題目能用，一個服務只能掛一個來源，來源本身不能再掛載其他服務（不能串接）。每個 instance 各有一份，刪除 instance 時會一併刪除。來源在執行時寫入的檔案（例如 PHP 上傳的檔案），掛載的服務也看得到，前提是來源的 Dockerfile 把要寫入的資料夾擁有者改成執行的使用者，而且只改這個資料夾，不要改整個掛載的資料夾，例如 `RUN mkdir -p /app/uploads && chown www-data /app/uploads`。`nginx-php-db` 的 nginx 會把看得到的每個 `.php` 檔都交給 PHP 執行，所以上傳到那裡的 `.php` 檔也會被執行，如果上傳的檔案不該執行，請在 web 服務的 `default.conf` 擋掉那裡的 `.php`，例如 `location ^~ /uploads/ { location ~ \.php$ { return 403; } }`。來源 image 在該路徑沒有內容時，掛載的資料夾一開始是空的。共用資料夾是在 build 時讓每個服務各拿一份，掛載則是在執行時共用同一個資料夾，兩者不同。用舊版 `nginx-php-db` 範本建立的題目仍會把網站複製進兩個 image，要改用掛載時，請把 web 的「掛載」設成 `php:/app`，取消勾選 web 的「共用資料夾」，再從 web 的 Dockerfile 移除 `COPY shared/app/ /app/`。
   檔案列表是一棵樹。點資料夾會展開或收合它，同時選取它，勾選方塊可以一次選多個項目，上方的篩選欄可以縮小列表。工具列會對已勾選的項目（沒有勾選時是選取的那一行）改名或搬移、搬移到資料夾、複製、下載（單一檔案直接下載，其他打包成 `.zip`）與刪除。也可以把項目拖曳到資料夾來搬移，或把桌面上的檔案拖曳到資料夾來上傳。搬移或複製的目標已經存在時，系統會先詢問是否覆蓋。
3. 發佈：app 會 build 各服務的 image 並推到 `localhost:5000`，然後建立 CTFd 題目，如果之前發佈過，就更新同一個題目。使用官方 image 的服務（例如 `mariadb:11`）會複製到 `localhost:5000/challsmith/mirror/<名稱>:<tag>`。
   發佈時 build context 裡的檔案權限是 `0644`、資料夾是 `0755`，所以腳本要用 `sh script` 執行，或在 `Dockerfile` 裡 `chmod +x`。
4. 查看發佈 log，裡面有 docker 的輸出。build 或 push 失敗時，發佈會停在那一步，不會動到 CTFd，已發佈的版本維持原樣。

設定頁（導覽列的「設定」）可以設定 instance 對外 port 的監聽位址：`0.0.0.0`（預設，從其他機器例如 Kali 也連得到）、`127.0.0.1`（只有這台 VM 連得到），或這台 VM 某張網卡的 IPv4 位址。頁面會預覽 CTFd 顯示的內容。修改只對新的 instance 生效，執行中的 instance 要重新啟動，或題目重新發佈後才會套用。填入特定 IP 的話，VM 匯出後 IP 會改變，每個 instance 都會無法啟動，所以要交給新人的 VM 請用 `0.0.0.0`。填入的是特定位址（不是 `0.0.0.0` 或 `127.x`）而且不是偵測到的 VM IP 時，頁面也會提醒。VM 開機時會偵測自己的 IP（取第一張非 Docker 的網卡）並提供給 chall-manager，監聽位址是 `0.0.0.0` 時 CTFd 就會顯示 `VM-IP:<port>`。沒有偵測到 IP 時，CTFd 會顯示 `VM-IP` 這個佔位字樣，新人要自行代換。IP 改變之後（DHCP、換了網路），請重新開機，或執行 `sudo systemctl restart challsmith-boot-reset`，這也會刪除執行中的 instance。

題目的狀態有 `draft`（從未發佈）、`modified`（上次發佈後有修改）與 `published`。可以在編輯頁修改 slug。改名後題目會顯示為「有未發佈的修改」，重新發佈時會更新 CTFd 上的同一個題目，並改用新的 image 名稱，舊的 image 由清理移除。刪除題目時，它在 CTFd 的題目與 instance 也會一併刪除，而如果 CTFd 上的題目被手動刪掉，再發佈時會建立新的題目。每個 instance 的 flag 都放在環境變數 `FLAG`，見「題目 image 怎麼讀 flag」。

### 題目列表

- 外觀：頂列可以切換語言（`zh-TW` 或 `en`）與主題（`signal`、`zinc`、`midnight`、`canvas` 或 `frost`），兩項選擇都記在 cookie 裡。
- 題目依分類分組，可以用表格或資訊卡顯示（切換鈕在工具列）。可以依分類與狀態篩選，也可以按 `/` 以名稱或 slug 搜尋。
- 順序：拖拉題目的把手，可以在同一個分類內移動，拖拉分類標題則會整組移動。用鍵盤時，先聚焦把手，按空白鍵拿起，用方向鍵移動，再按空白鍵放下。新順序會立刻儲存，並寫進 CTFd 中每個已發佈題目的 `position`，所以新人看到的順序也相同。搜尋或篩選時不能拖拉。要換題目的分類，請到編輯器修改，題目會移到新分類的最後面。儲存失敗，或是列表在另一個分頁被改過時，app 會顯示錯誤，並從 CTFd 重新載入順序。
- 新題目排在列表最後面。`order` 是保留字，不能當作 slug。

### 範本

| 範本 | scenario | 內容 |
|---|---|---|
| `php` | single | PHP 8.6 內建 web server，單一 container |
| `nginx-php-db` | multi | nginx、PHP-FPM 與 MariaDB，三個 container。網站放在 `shared/app/`，資料庫第一次啟動時執行的 SQL 放在 `shared/db/`。兩個子資料夾都至少要留一個檔案，否則 build 會失敗。nginx 會原樣提供 `shared/app/` 底下所有不以 `.php` 結尾的檔案，包含 `.git/`、`.env` 這類以點開頭的檔案，所以上傳前請先移除不想讓玩家看到的內容。網站只放在 php 的 image，nginx 在執行時以唯讀方式掛載 php 的 `/app`。PHP 在執行時寫入的檔案（例如上傳的檔案）nginx 也能提供，但前提是 PHP 的使用者能寫入那個資料夾（見「出題流程」的掛載說明） |
| `python-flask` | single | Python 3.15 與 Flask web app，單一 container |
| `node-nextjs` | single | Node.js 26 上的 Next.js 16 App Router app，單一 container |
| `tcp` | single | 以 socat 提供的 TCP 服務，單一 container，分類為 Pwn |

### 在自己的 Dockerfile 使用 Nexus

發佈時，每個服務的 build 都會收到五個 BuildKit secret：`nexus_apk`、`pip_conf`、`npmrc`、`goproxy` 與 `gosumdb`。沒有設定 Nexus 時它們是空的，所以同一份 `Dockerfile` 也能用官方來源 build。secret 只在對應的 `RUN` 執行期間存在，帳密不會進入 layer、`docker history` 或發佈記錄。要在自己的安裝步驟使用，請照範本的做法，在該行 `RUN` 掛入 secret，並在同一行讓指令讀它：

```dockerfile
# pip
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r requirements.txt
# npm
RUN --mount=type=secret,id=npmrc,required=false,mode=0444 \
    NPM_CONFIG_USERCONFIG=/run/secrets/npmrc npm ci
# Go
RUN --mount=type=secret,id=goproxy,env=GOPROXY,required=false \
    --mount=type=secret,id=gosumdb,env=GOSUMDB,required=false \
    CGO_ENABLED=0 GOOS=linux go build ./...
# apk：NEXUS_APK 是 repository 的根網址，完整的 RUN 見 backend/templates/tcp/app/Dockerfile
# --no-logfile 讓帳密不寫進 /var/log/apk.log（apk 3，Alpine 3.23 以後；較舊的 apk 沒有這個記錄檔，請拿掉這個參數）
RUN --mount=type=secret,id=nexus_apk,env=NEXUS_APK,required=false,mode=0444 \
    set -- socat; \
    if [ -z "${NEXUS_APK:-}" ]; then apk add --no-cache "$@"; \
    else v="$(cut -d. -f1,2 /etc/alpine-release)"; \
      apk add --no-cache --no-logfile --repositories-file /dev/null -X "$NEXUS_APK/v$v/main" -X "$NEXUS_APK/v$v/community" "$@"; fi
```

每個 secret 掛載都請保留 `required=false`，讓沒有提供 secret 時 build 照常進行。檔案形式的掛載另外要保留 `mode=0444`，讓任何 `USER` 都讀得到（像 Go 範例那樣的 `env=` 掛載沒有 mode）。沒有掛入 secret 的步驟會連官方來源，在公司網路內會失敗。

### 需要 PECL extension 的 PHP 題目

PHP 題目如果需要 PECL extension（redis、mongodb、apcu、imagick）或大量內建 extension，或只是想省掉安裝步驟，可以用 `FROM csftech/php-ext:8.3-fpm-alpine`。要鎖定修補版時，改用固定 tag，例如 `csftech/php-ext:8.3.37-fpm-alpine3.24`。image 由 [challsmith-base-images](https://github.com/csftech/challsmith-base-images) 建置，在公司內透過公司 proxy 拉取。

- php-fpm 不會幫你設定。如果 PHP 要讀 `FLAG`，必須自己加上 `clear_env = no`，做法同 `nginx-php-db` 範本。
- 8.6 的 image 目前沒有 redis、apcu、imagick，因為它們還無法在 PHP 8.6 上編譯。

## git 與備份

兩者都在 web app 的同步頁面。

- 設定：要填遠端網址（`https://`、`http://`、`file://` 或本機路徑）、使用者名稱、access token、分支（預設 `main`）與 repo 內的目錄（預設 `challenges`）。token 存在 web app 的資料庫裡，api 不會把它回傳，而 git 的連線會經過 `challsmith.env` 設定的公司 proxy。
- 匯出到 git：把每個題目提交成 `<目錄>/<slug>/` 並推送。每個題目的比對基準（上次同步時的狀態）只有在推送成功，或是沒有東西需要提交時，才會移動。推送失敗，或是只匯出而不推送時，基準維持不變，所以之後匯入時，git 上的舊版不會默默蓋掉你的修改。git 無法或不該儲存的檔案（路徑含 `.git` 資料夾或檔案，或是 `.git` 的 NTFS／HFS 別名、含控制字元，或同一個路徑既是檔案又是資料夾）不會進 git。匯出結果會列出這些檔案，它們仍保留在資料庫與備份檔中。有被略過檔案的題目會持續顯示有本機變更。之後從 git 匯入時也會保留它們，除非該題目發生衝突，而你選擇了 git 的版本。匯出時會照資料庫中儲存的樣子寫入題目檔案，不會套用任何 `.gitignore` 或 `.gitattributes`，因此升級後第一次匯出，可能會推送以前被排除的檔案。
- 匯入：先預覽，來源可以是 git repo，也可以是上傳的備份壓縮檔。系統會依資料庫、來源與基準，把每個題目歸入下列狀態之一：

| 狀態 | 意思 | 套用時 |
|---|---|---|
| `new` | 只存在於來源 | 建立題目 |
| `unchanged` | 兩邊相同 | 移動基準（僅限 git） |
| `source_changed` | 只有來源改過 | 以來源覆蓋資料庫 |
| `db_changed` | 只有資料庫改過 | 不做任何事 |
| `conflict` | 兩邊都改過 | 每個題目都要選 `source` 或 `db`，沒選就不能套用 |
| `deleted_here` | 已在這裡改名或刪除，舊資料夾還在 git | 不做任何事（略過） |

  下次匯出到 git 時，會刪掉已改名或已刪除題目的資料夾。在那之前，git 預覽會把這個資料夾標成 `deleted_here` 並略過。改名前做的備份檔仍然使用舊的 slug，還原時會多出一個題目。
  驗證不通過的題目會顯示為 `invalid` 並被略過。預覽之後如果有題目被改動，套用會被拒絕。
- 下載備份：把所有題目打包成 `.tar.gz`。它不會移動比對基準，因為這個檔案可能根本不會被匯入到任何地方。匯入備份也不會移動基準，因為基準只跟著 git（git 匯出與 git 匯入）走。備份裡可能是比基準更舊的內容，如果基準跟著移過去，之後從 git 匯入時，就會不經詢問地用舊版覆蓋掉較新的內容。套用備份只會寫入你選擇的內容，基準維持原樣。

## 發佈前清理

要把 VM 匯出給新人之前，請開啟 web app 的清理頁面並輸入 `CLEANUP`，或以 `aps`（或 root）執行 `sudo ./cleanup.sh`，它會要求相同的確認。清理會刪除：

- 所有 chall-manager 的 instance，以及殘留的 `challenge-*` container、網路與 volume。
- 所有不是管理者的 CTFd 使用者。
- 所有 web app 的 session，所以你也會被登出。
- 沒有任何東西需要的 Docker image 與本機 registry tag，接著清掉 build cache 與沒在用的匿名 volume，具名 volume 會保留。之後會對 registry 做 garbage collection，空間才會真的釋放，執行期間 registry 會短暫停止。
- Nexus 帳密 `/etc/challsmith/secrets/nexus.credentials`。

下列 image 與 registry tag 一律保留：

- 任何 container 使用中的 image，不論 container 是否在執行，所以 challsmith 的服務都包含在內。
- CTFd 題目會執行的 image，從每個 `dynamic_iac` 題目的 `additional` 讀取，單一 container 看 `image`，多 container 看 `services[].image`。
- registry 裡的 scenario，也就是 `challsmith/scenarios/*`。
- 範本的基底 image，包括 `backend/templates/**/Dockerfile` 裡每個 `FROM`，以及 `template.yml` 裡只指定 image 的服務（例如 `mariadb:11`），本機與 registry 裡的 mirror 副本都算。
- `challsmith.env` 的 `CLEANUP_KEEP_IMAGES` 列出的 image。格式是以逗號分隔、比對 `repo:tag` 的萬用字元，預設為 `csftech/php-ext:*,golang:1.27-alpine`，安裝與重新建置時要用 golang 建置 scenario。

registry tag 是依 manifest digest 刪除的，所以如果有保留的 tag 指向同一個 digest，這個 tag 也會留下。其他的都會移除，例如舊的 build、e2e 的 image、手動 pull 的 image，需要時可以透過 Docker Hub mirror 或下次發佈取回。確認之前，清理頁面會列出要移除與保留的項目，`sudo ./cleanup.sh --dry-run` 會印出同樣的清單，不做任何變更。instance 關閉之後會重新計算一次清單，只有那些 instance 用到的 image 也會一併移除。

在 web app 刪除題目時，也會一併移除它 build 出來的 image，本機與 registry 都會刪。這時不做 garbage collection，空間要等下次清理才會釋放。

題目、git 設定與 CTFd 管理者帳號都會保留。

## 手動建立題目

1. 先 build 題目 image 並推到本機 registry，例如 `docker build -t localhost:5000/challsmith/my-chall:v1 .` 與 `docker push localhost:5000/challsmith/my-chall:v1`，用 `aps`（或其他 docker 群組的使用者）執行。`tests/e2e/fixtures/` 目錄裡有可以直接使用的題目。
2. 在 CTFd 進入 Admin、Challenges，建立類型為 `dynamic_iac` 的題目，名稱、分類、說明與分數照一般題目填寫。
3. scenario 填 `registry:5000/challsmith/scenarios/single:v1` 或 `registry:5000/challsmith/scenarios/multi:v1`。
4. 依下面的表格填入 `additional` 的鍵。`image` 或 `services` 裡的 image 就是步驟 1 推送的那個，以 `localhost:5000/...` 表示。
5. 不要建立靜態 flag。plugin 會同時接受靜態 flag 與 instance 的 flag，建立靜態 flag 之後，所有人都能用同一個字串過關。

### 題目 image 怎麼讀 flag

每個 container 都會拿到環境變數 `FLAG`，例如 `APS{php_strcmp_array_3f9a1c07e2b84d65}`，格式是 flag 範本、底線，再接上 instance 的 identity（chall-manager 產生的 64 位元亂數）。不論 flag 範本多短，不同 instance 拿到相同 flag 的機率都極低，instance 存在期間 flag 也不會變，管理者還能從提交的 flag 看出它屬於哪個 instance。image 裡不能包含 flag，由 entrypoint 或程式在啟動時讀取 `FLAG`，例如寫成 `/flag.txt` 或寫進資料庫。multi 題目的每個服務都會拿到 `FLAG`，服務的 `env` 裡若也設了 `FLAG` 會被覆蓋。每個 instance 的 flag 都不同，同一位新人刪掉 instance 再重開，也會拿到新的 flag。

### single 的鍵

| 鍵 | 說明 | 預設 |
|---|---|---|
| `image` | 完整的 image 位置，例如 `localhost:5000/challsmith/my-chall:v1` | 必填 |
| `flag` | flag 範本的內文，例如 `php_strcmp_array` | 必填 |
| `port` | container 內部的服務 port（1-65535） | `80` |
| `protocol` | `http` 產生 `http://<host>:<port>`，`tcp` 產生 `nc <host> <port>`。監聽位址是預設的 `0.0.0.0` 時，`<host>` 是 VM 的 IP（沒有偵測到時是佔位字樣 `VM-IP`），只有 `127.0.0.1` 會是 `localhost`，其他情況就是該位址本身 | `http` |
| `flag_prefix` | flag 外層的格式，結果為 `APS{...}` | `APS` |
| `memory` | 記憶體上限，整數加上 `m` 或 `g`，例如 `256m`、`1g` | `256m` |
| `cpus` | CPU 上限，大於 0 的數字 | `0.5` |

### multi 的鍵

`flag`、`flag_prefix`、`protocol`、`memory` 與 `cpus` 的意義同 single，資源上限套用在每個 container。`services` 必填，內容是一個放著清單的 JSON 字串：

```json
[
  {"name": "web", "image": "localhost:5000/challsmith/sqli-1-web:ab12", "port": 80, "entry": true},
  {"name": "php", "image": "localhost:5000/challsmith/sqli-1-php:ab12"},
  {"name": "db",  "image": "mariadb:11", "env": {"MARIADB_ROOT_PASSWORD": "x"}}
]
```

| 服務欄位 | 說明 |
|---|---|
| `name` | 必填，只能用小寫字母、數字與 `-`，不可重複，同時也是其他服務連線用的 network alias。 |
| `image` | 必填。 |
| `entry` | 必須剛好有一個服務設為 `true`，只有它會發佈，port 隨機分配並綁在設定的監聽位址（預設 `0.0.0.0`）。 |
| `port` | 入口服務必填（1-65535）。 |
| `env` | 選填，額外的環境變數。 |
| `mount` | 選填，格式為 `{"from": "<來源服務>", "path": "<絕對路徑>"}`，規則同編輯頁的「掛載」。每個 instance 各有一個 volume，內容來自來源服務的 image 在該路徑的檔案，這個服務以唯讀方式掛載。 |

## 測試

scenario 的單元測試，在 build 用的同一個 container image 裡執行：

```
docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...
```

端對端測試在已安裝的 VM 上以 `aps` 執行，會先 build 並推送 `tests/e2e/fixtures/` 的 image，透過 CTFd API 建立 instance，並操作 3000 port 的 web app（建立、編輯、發佈、重新發佈、build 失敗、登入與 Origin 檢查、備份與匯入預覽，以及拖拉順序會寫到 CTFd 的 `position` 與新人的題目列表）。執行程式會從 `challsmith.env` 讀取 `WEB_ADMIN_USER` 與 `WEB_ADMIN_PASSWORD`。清理測試會刪除所有新人與 web session，所以最後才以獨立的 pytest 執行，其他測試失敗時也照樣執行，之後執行程式會檢查是否還有 `challenge-*` container 與 volume 殘留：

```
tests/e2e/run.sh
```

測試程式裡的 pip 會從 `aps` 的 Docker client 設定（`~/.docker/config.json` 的 `proxies` 區段）取得 proxy。如果在那裡設了 proxy，`noProxy` 必須包含 `localhost` 與 `127.0.0.1`，否則測試連 CTFd 的流量會被送到 proxy。

測試程式會把一份 `pip_conf` build secret 掛進跑 pip 的容器，產生方式與發佈時相同：沒有設定 `NEXUS_PYPI_URL`（環境變數或 `challsmith.env`）時是空檔案，帳密只會從 `NEXUS_CREDENTIALS` 指定的檔案讀取。

`ops` 隔離檢查以 root 執行。只要 `ops` 連得到任何服務的 container、有對外 port 的 instance 的 container（防火牆的 `br-*` 規則涵蓋所有 container 網路，但腳本只檢查有對外 port 的 container）、chall-manager 或 registry，或是連得到 127.0.0.1:3000 的 web app，或是 `aps` 連不到 web app，或是暫時的 `challenge-isocheck` 網路上的 container 連得到任何平台服務，或是 `ops` 連不到 CTFd 與 instance 的對外 port，檢查就會失敗。綁在 `0.0.0.0` 的 instance 會分別用 127.0.0.1 與 VM IP 檢查，綁在其他位址的就用它自己的位址檢查。另外還會啟動兩個暫時的一般 container（不是 chall-manager 的 instance），container port 分別是 3000 與 5000，確認 `ops` 經由 VM IP 連得到，而 container IP 仍然連不到。VM 沒有全域 IPv4 位址時，會略過 VM IP 的檢查：

```
sudo tests/ops-isolation.sh
```

## 已知限制

1. instance 不會在 VM 重開機或 Docker 重新啟動後保留，這是刻意的設計。Docker 可能替重新啟動的 container 分配新的對外 port，CTFd 就會顯示失效的連線網址。因此 instance 的 container 以重啟策略 `no` 建立，開機以及每次 Docker 啟動時，由 `challsmith-boot-reset.service`（`install.sh` 會安裝並啟用，腳本是 `infra/boot/reset-instances.sh`）最多等五分鐘，等 api 與 chall-manager 就緒後執行 `cleanup.sh --instances-only --yes`，刪除所有 chall-manager instance 與殘留的 `challenge-*` container、network 和 volume，CTFd 使用者與 web 登入狀態則保留。新人事後重新開一個 instance 即可，flag 也會跟著改變。剛開機時請先等重設完成（用 `systemctl status challsmith-boot-reset` 確認）再開 instance，因為重設期間開的 instance 可能被刪掉。這個 unit 失敗時會記錄在 journal（`journalctl -u challsmith-boot-reset`），不會影響其他服務。
2. php 單一 container 的題目使用 `php -S`，它是單執行緒，一台 VM 只有一位新人使用時沒有問題。
3. 拿到 vmdk 的人都能取得 root，動態 flag 只能防止新人互相抄 flag，真正的管控方式是 writeup 與口頭確認。
4. 匯入預覽存在 api 的記憶體中，保留 30 分鐘，所以 api 重新啟動後，必須重新預覽。
5. web app 只回應 `WEB_ALLOWED_HOSTS` 列出的 Host 名稱（預設為 `localhost:3000,127.0.0.1:3000`），目的是防止 DNS rebinding。如果要用別的名稱連到這台 VM，請在 `challsmith.env` 加上該名稱（以逗號分隔），其他 Host 會收到 421。
6. web app 只有一個帳號，而且它以 CTFd 的管理者帳號登入 CTFd，所以兩邊的密碼必須同步。
7. 題目有 instance 啟動失敗時（例如監聽位址不在這台 VM 上，或是 image 拉不下來），刪除該題目可能會留下它其他執行中的 instance（chall-manager v0.6.7）。清理頁的 instance 步驟、重新開機，或 `sudo ./cleanup.sh --instances-only` 都可以移除它們。

## 疑難排解

建立 instance 失敗時，CTFd 只會顯示「Scenario does not match specification.」，真正的錯誤訊息在 chall-manager：

```
cd /opt/challsmith
docker compose -p challsmith logs chall-manager
docker compose -p challsmith exec chall-manager ls /var/lib/pulumi/logs
```

Pulumi 的 log 放在 `cm-pulumi` volume，也就是 chall-manager 內的 `/var/lib/pulumi`。常見原因有 `additional` 的鍵填錯（scenario 會指出是哪一個）、image 沒有推到 `localhost:5000`，以及沒有安裝 Pulumi docker plugin。

## 安全注意事項

- `ops` 不在 docker 群組，`/opt/challsmith` 的權限是 750，`challsmith.env` 是 600。
- chall-manager 掛載了 `docker.sock`，等同於這台 VM 的 root 權限，所以這台 VM 只適合拿來做用完即丟的訓練。
- 平台服務（CTFd、web app、registry）只綁在 127.0.0.1。instance 的 port 預設綁在 `0.0.0.0`，同一個網段的機器都連得到，可以在設定頁修改監聽位址，例如改成 `127.0.0.1` 只允許本機連線。instance 刻意留有漏洞，在不受信任的網路上請把監聽位址設為 `127.0.0.1`，或改用 host-only 網路。
- VM 本身連得到 container 的網路，所以用 nftables 的 `inet challsmith_ops` 表限制 `ops`（`/etc/challsmith/ops-firewall.nft`，開機時由 `challsmith-ops-firewall.service` 載入）。`ops` 的對外連線預設全部拒絕，只有 loopback 例外（只比對 `ops` 擁有的 socket，其他使用者不受影響）。規則先拒絕 `ops` 送進 Docker bridge（`docker0`、`br-*`，包含每個 instance 專屬的 network）的所有流量，以及送往本機所有位址上 registry port 5000 與 web app port 3000 的流量，接著放行其餘的 loopback，最後拒絕所有其他流量。比對 3000 與 5000 時看的是 `ops` 實際撥出的 port（`ct original proto-dst`），而不是轉換後的 port，所以 `ops` 仍然連得到 container port 是 3000 或 5000 的 instance 的對外 port，直接連 3000 或 5000 則依然被拒絕。（Docker 會在這道過濾之前，把連往 VM 自己位址與對外 port 的連線轉換掉，但過濾時看到的仍然是 loopback 流量，所以 `br-*` 的規則比對不到，規則必須用撥出的 port。）`ops` 仍然連得到 127.0.0.1:8000 的 CTFd、instance 的 port（127.0.0.1 經過 Docker 以 root 執行的 port proxy，VM 自己的位址則經過 Docker 的位址轉換），以及 Burp proxy 這類本機監聽的服務。少了這道防火牆，`ops` 就能呼叫不需登入的 chall-manager API 讀到每個 instance 的 flag、讀取 redis 裡的 CTFd session，或是推一個 scenario 到 registry，讓 chall-manager 帶著 `docker.sock` 執行。預設拒絕也會擋掉軟體的遙測與更新檢查（Burp、Firefox）。DNS 查詢仍會經由本機的 stub（127.0.0.53，由其他使用者執行）解析，所以 `ops` 查得到名稱卻連不上。代價是 `ops` 在這台 VM 上無法連上網際網路，不能瀏覽網頁，也不能使用 Burp 的 BApp Store 與更新或 Firefox 附加元件，公司內部網路同樣連不到。
- 防火牆採失敗即關閉：`challsmith-ops-firewall.service` 先讓 `ops` 帳號過期，規則載入成功後才解鎖，所以載入失敗時 `ops` 無法登入（`aps` 不受影響）。Docker 會把每個 instance 專屬的 `challenge-*` 網路與 compose 網路隔開，`tests/ops-isolation.sh` 會驗證這點。
- 匯出 VM 之前，請先執行清理（見「發佈前清理」）。`sudo ./cleanup.sh` 會在 `api` container 內執行清理指令並要求確認。
- web app 的登入：只有 `challsmith.env` 裡的一個帳號，以固定時間比對。session 是放在 `HttpOnly`、`SameSite=Strict` cookie 裡的隨機 token，效期 12 小時，資料庫只存它的 BLAKE3 雜湊值，所以拿到資料庫也無法登入。瀏覽器只會連到 `web`，由 `web` 代為呼叫 `api`，而 `api` 除了登入以外的每個端點都會自己驗證 session，所以擋住請求的並不是只有 `web`。寫入請求的 `Origin` 其 host 必須與請求的 `Host` 相同，而且這個 `Host` 必須在 `WEB_ALLOWED_HOSTS` 內，`Host` 不在其中的請求會被拒絕，瀏覽器也無法連到 `/api/auth/*` 這些路由。
- `api` 掛載了 `docker.sock`，所以登入 web app 就等於取得這台 VM 的 root 權限。因此防火牆同樣擋住 `ops` 連往 3000 port，而且防火牆載入失敗時，`ops` 帳號會維持過期狀態。
- 這道防火牆要靠 Docker 預設的 userland proxy 才能運作。如果在 `daemon.json` 設了 `"userland-proxy": false`，loopback 上連往對外 port 的流量會被轉進 bridge，`ops` 連 CTFd 也會被擋，所以請維持預設值。
- Nexus 帳密：只存放在 `/etc/challsmith/secrets/nexus.credentials`（root、`0600`），不會出現在 `challsmith.env`、`/opt/challsmith`、image layer、build 參數或發佈記錄。發佈前清理會刪除這個檔案，之後要再 build，需要把檔案放回去並執行 `sudo ./install.sh`。compose 的 build secret 預設是空檔案，所以手動執行 `docker compose up --build` 會從官方來源 build，要套用 Nexus 請執行 `sudo ./install.sh`。
