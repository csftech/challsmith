[English](../en/install.md) | 繁體中文

# 安裝

這一頁寫給設定 VM 的人，內容包括在 Ubuntu Desktop 或 Alpine 上安裝、重新安裝、解除安裝，以及公司網路裡使用 proxy 與 Nexus 的設定。

## 需求

challsmith 可以安裝在兩種系統上：

- Ubuntu 26.04 Desktop，也就是出題機，要能直接或經由公司 proxy 連上網路。
- Alpine Linux，也就是交付給學員的 VM：
  - VM 的韌體要設成 UEFI，`setup-alpine` 才會安裝 GRUB，因為安裝程式要用 GRUB 的核心參數啟用 AppArmor。
  - 根目錄沿用 `setup-alpine` 建立的 ext4，有沒有使用 LVM 都可以。`finalize.sh` 要用 zerofree 把根目錄沒有使用的區塊寫成零，而 zerofree 只支援 ext2、ext3 與 ext4。
  - 要能直接連上網路，或經由公司 proxy 與 Nexus。

兩種系統都需要 Docker Engine 27 以上，安裝程式會安裝 Docker，引擎版本較舊或沒有 `docker buildx` 時會停止。

## 安裝

在 Ubuntu Desktop 上的步驟如下（Alpine 見[在 Alpine 上安裝](#在-alpine-上安裝)）：

1. 把 repo 複製到 VM，執行 `cp challsmith.env.example challsmith.env` 後編輯。
   - CTFd 管理者的名稱與 email 必填。
   - `CTFD_ADMIN_PASSWORD`、`WEB_ADMIN_PASSWORD`（web app 的密碼，`WEB_ADMIN_USER` 是它的帳號，預設為 `admin`）、`CTFD_SECRET_KEY`、`CTFD_DB_PASSWORD` 與 `APP_DB_PASSWORD`（web app 的 PostgreSQL）留空時會自動產生。
   - 產生管理者密碼的那次安裝會在最後印出一次，之後可以用 `sudo grep ADMIN_PASSWORD /opt/challsmith/challsmith.env` 讀取這兩個密碼。
   - 每次重新執行時，已安裝的值都優先於 repo 裡的 `challsmith.env`，所以要改其中一個值時，請編輯 `/opt/challsmith/challsmith.env` 再重新執行 `sudo ./install.sh`。
   - web app 以 CTFd 的管理者帳號登入 CTFd。
   - `CM_MANA_TOTAL` 是每位使用者的 mana 上限，預設為 0，代表不限制（見 [Mana](#mana)）。
2. 執行 `sudo ./install.sh`，可以重複執行。它會做下列事情：
   - 安裝 Docker，並寫入 Docker daemon 的 proxy 設定。
   - 建立使用者 `aps`（docker 群組）與 `ops`（已存在的 `ops` 會被移出 docker、sudo、adm 與 lxd 群組）。
   - 安裝 `ops` 的防火牆與 instance 的防火牆，並把 Docker 的位址池設為 172.16.0.0/12 切成 /24，寫入 `/etc/docker/daemon.json`（見[題目 instance 的防火牆](security.md#題目-instance-的防火牆)）。
   - 在 `/etc/firefox/policies/policies.json` 把 Firefox 的 `network.notify.changed` 設為 false，檔案裡的其他政策保持不變。啟動 instance 會讓 VM 的網路變動，不設定的話 Firefox 會切斷啟動請求（見[重新整理後才出現連結](troubleshooting.md#重新整理後才出現連結)）。
   - 把 repo 複製到 `/opt/challsmith`（`frontend/` 與 `backend/` 會完全同步，repo 刪掉的檔案在那裡也會刪掉）。
   - 啟動 compose 專案，由 api build 並推送 scenario。
   - 安裝 PortSwigger 最新版的 Burp Suite Desktop，重新執行時 PortSwigger 有新版才會更新，否則略過下載。

   PortSwigger 下載時不提供 checksum，所以安裝檔不會驗證。第一次開啟時，Burp 會讓使用者選擇 Professional 或 Community，新人選 Community 即可，不需要授權。
   從沒有 instance 防火牆的版本升級時，Docker 會因為位址池的設定重新啟動一次，執行中的 instance 會像重新開機時一樣被重設，題目不受影響，玩家從 CTFd 重新啟動 instance 即可。安裝期間、新的 scenario 推送之前啟動的 instance 會留在舊的、不受限制的網路上，所以安裝程式推送之後如果找到這樣的 instance，會再重設所有 instance，並印出一行說明。
3. 設定密碼：`sudo passwd aps` 與 `sudo passwd ops`。
4. 開啟 `http://127.0.0.1:8000`，用管理者帳號登入 CTFd（密碼見步驟 1）。web app 在 `http://127.0.0.1:3000`，帳密是 `WEB_ADMIN_USER` 與 `WEB_ADMIN_PASSWORD`。

如果在 CTFd 裡改了管理者密碼，要把 `/opt/challsmith/challsmith.env` 的 `CTFD_ADMIN_PASSWORD` 一併改掉，再重新執行 `sudo ./install.sh`，否則 web app 會連不上 CTFd。

在 web app 推出之前安裝的環境，會留下過時的 `/opt/challsmith/api` 目錄，安裝程式不會刪除它，可以自行手動移除。

### Mana

預設不限制 mana：`CM_MANA_TOTAL=0` 時 CTFd plugin 會忽略 mana，新人可以同時開任意數量題目的 instance。

web app 裡每個題目的 `mana` 欄位（預設 0）只有在 `CM_MANA_TOTAL` 設為正整數時才有作用，此時同一位使用者所有執行中 instance 的 mana 總和不能超過它。

既有的安裝是從舊範例複製了 `CM_MANA_TOTAL=5`，請在 `challsmith.env` 改成 `0` 並重新執行 `sudo ./install.sh` 來解除限制。

### CTFd 首頁

每次執行 `sudo ./install.sh`，都會用 `infra/ctfd/index.md` 設定 CTFd 首頁，也就是新人看到的歡迎頁，Alpine 則用 `infra/ctfd/index-alpine.md`，內容是寫給從 Kali VM 開啟 CTFd 的學員。要修改文字，請編輯 repo 裡對應系統的檔案，再重新執行 `sudo ./install.sh`（Alpine 上是 `./install.sh`）。在 CTFd 管理介面修改首頁的內容，會在下次安裝時被覆蓋。

## 在 Alpine 上安裝

Alpine 上的安裝程式只為學員準備 CTFd，不裝 web app、Burp Suite 與 Firefox 設定，也不建立 `aps` 與 `ops` 帳號。Docker Compose 以 root 執行，CTFd 在 VM 的所有位址上監聽 port 8000，讓學員從自己的 Kali VM 連進來。下列步驟都以 root 執行：

1. 取得程式：先執行 `apk add git`，再執行 `git clone <challsmith repo 的網址>` 與 `cd challsmith`。在公司網路裡：
   - 執行這些指令之前，只在當下的 shell 設定 proxy：`export http_proxy=<proxy 網址> https_proxy=<proxy 網址>`。`finalize.sh` 會刪掉 root 的 shell history，所以這行指令不會留在交付的 VM。
   - 不要把 proxy 的帳密寫進 `/etc/apk/repositories` 或 Git 的設定（例如 `git config --global http.proxy`），這些檔案會留在交付的 VM。
   - 如果在 `setup-alpine` 回答了 proxy 的問題，`finalize.sh` 會刪掉它寫下的 `/etc/profile.d/proxy.sh`。
2. 執行 `cp challsmith.env.example challsmith.env` 後編輯，寫法和 Ubuntu Desktop 相同（見[安裝](#安裝-1)），CTFd 管理者的名稱與 email 必填。在公司網路裡安裝時，請見[公司網路](#公司網路)。
3. 執行 `./install.sh`，只要執行一次。它會做下列事情：
   - 啟用 Alpine 的 community 套件來源，安裝 Docker、nftables、zerofree、open-vm-tools 與其他需要的套件。
   - 把 instance 防火牆與開機服務安裝成 OpenRC 服務 `challsmith-firewall` 與 `challsmith-boot`。每次開機時，開機服務都會把 CTFd 的網址寫在登入提示上，並重設題目 instance。
   - 啟動和 Ubuntu Desktop 相同的服務，只有 web app 不啟動。
   - 記下執行 `install.sh` 的資料夾，`finalize.sh` 最後會刪除它。
   - 最後一步設定 AppArmor。

   結尾會印出 CTFd 的網址、自動產生的 CTFd 管理者密碼與下一步，密碼只在產生它的那次安裝印出，之後可以用 `grep CTFD_ADMIN_PASSWORD /opt/challsmith/challsmith.env` 讀取。
4. 執行 `reboot` 重新開機，AppArmor 從這時開始生效。之後每次開機，登入提示都會顯示 CTFd 的網址，例如 `CTFd: http://<VM-IP>:8000`。
5. 用 `release.sh` 發佈題目，見[在 Alpine 上發佈](release.md#在-alpine-上發佈)。

設定 AppArmor 的那一步失敗時，例如 VM 不是以 GRUB 開機，安裝會在最後印出 `AppArmor is not turned on: fix the error above first.`，以非 0 的結束碼結束，上面的訊息會說明要怎麼處理（見[重新開機後 AppArmor 沒有啟用](troubleshooting.md#重新開機後-apparmor-沒有啟用)）。這時其他步驟都已經完成，排除原因之後可以再執行一次 `./install.sh`。

## 解除安裝

`sudo ./uninstall.sh` 會把 challsmith 從 VM 移除。它會先列出要刪除的項目，輸入 `yes` 才會執行（加 `--yes` 可略過確認）。會移除的項目有：

- 所有 Docker container、image、network 與 build cache（範圍是整個 Docker，不只 challsmith 的部分，Docker 還有其他用途的機器請勿執行）。
- challsmith 的 systemd 服務、`ops` 防火牆與 instance 防火牆（服務、Docker 的 drop-in 與 `inet challsmith_instances` 表）。
- `/etc/challsmith`（含 Nexus 帳密）以及 `/opt/challsmith`。

會保留的項目有：

- Docker volume（題目、CTFd 的使用者與解題紀錄、存放 scenario 與題目 image 的 registry），以及 `/opt/challsmith/challsmith.env`，因為裡面自動產生的密碼要跟這些資料對得上。之後再執行 `sudo ./install.sh` 就能接回原本的資料（有使用 Nexus 的話，請先放回 `nexus.credentials`）。設定頁的監聽位址與等候上限存放在 `/etc/challsmith`，重裝後會回到預設值 `0.0.0.0` 與 30 秒，改過的話請重新設定（見[設定頁](authoring.md#設定頁)）。
- Docker 本身、proxy 設定、`/etc/docker/daemon.json` 裡的位址池、Burp Suite、Firefox 政策與使用者 `aps`、`ops`。腳本最後會列出所有保留的項目。

加上 `--volumes` 會連所有 Docker volume 與那份 `challsmith.env` 一起刪除，而且無法復原。

在 Alpine 上請以 root 執行 `./uninstall.sh`，它移除的是 OpenRC 服務 `challsmith-firewall` 與 `challsmith-boot`，以及 `/etc/conf.d/docker` 裡 challsmith 的區塊，Docker 的 proxy 設定就在這個區塊裡。除了 Docker volume 與 `challsmith.env`，它還會保留安裝程式加裝的套件、`/etc/docker/daemon.json`、`/etc/apk/repositories` 裡的 community 套件來源、`/etc/default/grub` 核心參數 `lsm=` 裡的 `apparmor`，以及 `/etc/issue` 裡登入提示上的 CTFd 那一行。

## 公司網路

### proxy

主機上的 apt 與 GitHub release 下載會經過公司 proxy，Docker daemon 也透過它拉取 image。Alpine 上由 apk 取代 apt，`release.sh` 從 Git 匯入時也和 web app 的 Git 同步一樣經過 proxy，Docker 的 proxy 設定則放在 `/etc/conf.d/docker`。

啟動 image build 的 docker client（安裝時的 compose、發佈題目時的 web app）同樣會帶 proxy，因為 BuildKit 是透過 client 而不是 daemon 去取得 registry 的登入 token，Docker Hub 的匿名 token 也一樣，build 裡的 `RUN` 步驟預設則拿不到 proxy 的設定。
只有掛載下列 proxy secret 的步驟才會拿到這些設定。

除此之外，proxy 只用於 CTFd plugin 的 `git clone`（透過 `clone_https_proxy` 與 `clone_no_proxy` 這兩個 build secret，以及 `GIT_SSL_NO_VERIFY`）、web app 的 Git 同步，以及透過下列 secret 提供給題目的 build。web app 從 `/etc/challsmith/secrets` 裡的 `upstream_http_proxy`、`upstream_https_proxy` 與 `upstream_no_proxy` 三個檔案讀取 proxy（資料夾 `0700`、檔案 `0600`、擁有者 root），由 `install.sh` 依 `challsmith.env` 的 `HTTP_PROXY`、`HTTPS_PROXY` 與 `NO_PROXY` 寫入。

發佈題目時，每個服務的 build 都會收到三個 BuildKit secret：`https_proxy`（`HTTPS_PROXY`）、`no_proxy`（`NO_PROXY`）與 `git_ssl_no_verify`（只有 `GIT_SSL_NO_VERIFY` 剛好是 `true` 時才是 `true`，否則是空的）。沒有設定 proxy 時它們是空檔案。含帳密的 proxy 網址絕不會交給 build，此時 `https_proxy` 是空的，發佈記錄也會說明。只有掛載它們的 build 步驟才會拿到 proxy 的設定，但 build 的網路並不會擋 proxy，步驟只要知道 proxy 的位址，一樣能使用它。`nginx-php-mongo` 範本只在 composer 那一步掛載，用來連 GitHub，而 scenario 的 build 與安裝程式不會拿到這些 secret。要在自己的 Dockerfile 使用，見[在自己的 Dockerfile 使用公司 proxy](authoring.md#在自己的-dockerfile-使用公司-proxy)。

image build 時安裝的套件（apk、pip、npm、Go module）仍然不經過 proxy，有設定 Nexus 時從 Nexus 取得（見 [Nexus 套件來源](#nexus-套件來源)），沒設定時就需要直接連上網際網路，所以在公司網路內請設定 Nexus。請在 `challsmith.env` 設定：

| 設定 | 用途 |
|---|---|
| `HTTP_PROXY`、`HTTPS_PROXY`、`NO_PROXY` | apt、Docker daemon（拉取 image）、image build 的 docker client（取得 registry token）、從 GitHub release 下載 Pulumi plugin、Burp Suite 的下載、CTFd plugin 的 `git clone`（只用 `HTTPS_PROXY` 與 `NO_PROXY`）、web app 的 Git 同步，以及題目 build 的 proxy secret。`localhost`、`127.0.0.1` 與 `registry` 一律會加進 `NO_PROXY`。 |

proxy 絕不會傳給本專案的服務 container 或題目 container（compose 把所有 proxy 變數設為空值，scenario 對題目 container 則設為空值，並把 `NO_PROXY` 與 `no_proxy` 設為 `*`，因為有些 client 例如 mongosh 會把空的 `ALL_PROXY` 當成 proxy），因此題目 container 永遠拿不到 proxy 設定。題目 container 只連得到 192.168.0.0/16（見[題目 instance 的防火牆](security.md#題目-instance-的防火牆)），而 proxy 在其他內網範圍，所以連不到 proxy。如果 `HTTP_PROXY`、`HTTPS_PROXY` 或 `NEXUS_*` 網址的主機解析到 192.168.0.0/16 之內，`install.sh` 會顯示警告（只顯示主機名稱），因為 instance 連得到那個位址。

### scenario 的建置

由 api build scenario 時使用 `NEXUS_GOPROXY` 與 `NEXUS_GOSUMDB`（見 [Nexus 套件來源](#nexus-套件來源)），沒有設定時使用官方的 Go proxy。使用 Nexus 時，build scenario 的過程不需要連到 `storage.googleapis.com`（公開的 proxy 會把部分 module 轉址到那裡，Nexus 不會）。

build 以 `CGO_ENABLED=0`、`GOOS=linux` 與 `GOTOOLCHAIN=local` 執行，Go 不會下載 toolchain，所以 `go.mod` 比 `golang:1.27-alpine` image 新時，build 會直接失敗。

只有在開發用 VM 上（不屬於安裝流程），本機的 `go` 若比 `go.mod` 舊，執行 `go test` 會下載 toolchain，這個下載同樣會連到 `storage.googleapis.com`，請改用[測試](development.md#測試)裡的 golang container。

### Pulumi docker plugin

安裝程式會從 GitHub release 下載 Pulumi docker provider plugin（裝進 chall-manager 的 Pulumi home，也就是 volume `cm-pulumi`），並用旁邊的 checksum 檔驗證（pulumi-docker 只提供 SHA-1）。

設好 proxy 變數後，這個下載不需要其他設定。如果 proxy 會用自己的憑證重新簽發 HTTPS 連線，請設定 `GIT_SSL_NO_VERIFY=true`，下載時就會略過 TLS 憑證檢查（`curl -k`）。

如果要改用別的來源，把 `PULUMI_DOCKER_PLUGIN` 設成另一個 URL 或本機檔案的絕對路徑。

- URL 會用同目錄的 checksum 檔驗證。
- 本機檔案則要把 `PULUMI_DOCKER_CHECKSUMS` 設成本機的 checksum 檔，否則會略過驗證並顯示警告。
- checksum 檔與下載檔來自同一個主機，所以這項檢查只能發現檔案損毀，無法防範主機本身被入侵。設了 `GIT_SSL_NO_VERIFY=true` 時，兩個檔案都不驗證憑證，所以連線被竄改也發現不了。

plugin 版本從 `infra/scenarios/go.mod` 讀取（pulumi-docker v5.3.0），自行提供的 plugin 也必須是這個版本。

### 不再讀取的設定

舊版的 `GOPROXY`、`GOSUMDB`、`DOCKER_REGISTRY_MIRROR`、`ORAS_TARBALL`、`ORAS_CHECKSUMS`、`BURP_VERSION`、`BURP_DOWNLOAD_URL` 與 `BURP_SHA256` 已不再讀取，仍有設定時安裝程式會提出警告。

以前用 `DOCKER_REGISTRY_MIRROR` 安裝過的環境，`/etc/docker/daemon.json` 裡會留著 `registry-mirrors`（原始檔案在 `daemon.json.bak`），mirror 已經不存在時請自行移除。

### PECL base image

需要 PECL extension 的 php-fpm base image 不在這裡 build，因為公司內沒有 PECL proxy。請在公司外先包好，再透過公司 proxy 拉取。使用方式見[需要 PECL extension 的 PHP 題目](authoring.md#需要-pecl-extension-的-php-題目)。

## Nexus 套件來源

Docker Hub 的 image 仍然透過 proxy 拉取，但 image build 時安裝的套件（apk、pip、npm、Go module）可以改從公司的 Nexus 取得，不必連官方來源。這些設定都是選填，全部不設定時，build 與以前一樣使用官方來源。

- 在 `challsmith.env` 設定 `NEXUS_APK_URL`、`NEXUS_PYPI_URL`、`NEXUS_NPM_URL`、`NEXUS_GOPROXY`、`NEXUS_GOSUMDB` 其中需要的項目（見 `challsmith.env.example`）。網址不含帳密，`NEXUS_GOPROXY` 與 `NEXUS_GOSUMDB` 也用於 build scenario。
- 帳密放在 `challsmith.env` 旁邊的 `nexus.credentials`（複製 `nexus.credentials.example`），共兩行：`NEXUS_USER=` 與 `NEXUS_PASSWORD=`。Nexus 不需要登入時，不放這個檔案即可。
- `sudo ./install.sh` 會把它移到 `/etc/challsmith/secrets/nexus.credentials`（目錄 `0700`、檔案 `0600`、擁有者 root），並刪除 repo 裡的那一份，也不會放進 `/opt/challsmith`。repo 裡沒有新檔案時，沿用已存放的那一份。
- `GIT_SSL_NO_VERIFY=true` 會讓 CTFd plugin 的 `git clone` 與 Pulumi plugin 的下載略過 TLS 憑證檢查，適用於 proxy 使用自簽憑證的環境。它也決定題目 build 的 `git_ssl_no_verify` secret，只有值剛好是 `true` 才生效。
- apk、pip 與 npm 可以使用 http 的 Nexus，但帳密會以明碼在公司網路上傳送。Go 不會拿到帳密，所以 Nexus 裡的 Go proxy 與 checksum 倉庫要允許匿名讀取。憑證由內部 CA 簽發的 Nexus 目前尚不支援。
- 公司 proxy 現在只用於拉取 image（daemon，以及 build 的 docker client 取得 registry token）、CTFd plugin 的 `git clone`，以及 web app 自己的 Git 同步（`/etc/challsmith/secrets` 裡的 proxy 檔案）。題目 build 的 `RUN` 步驟只有在掛載 proxy secret 時才會經過 proxy（見 [proxy](#proxy)）。

需要 Docker Engine 27 以上，因為 build 是用 BuildKit secret 傳遞帳密。`install.sh` 會檢查版本，也會檢查 `docker buildx` 是否可用。

要在自己的 Dockerfile 使用 Nexus secret，見[在自己的 Dockerfile 使用 Nexus](authoring.md#在自己的-dockerfile-使用-nexus)。
