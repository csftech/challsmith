[English](../en/authoring.md) | 繁體中文

# 出題

這一頁寫給出題者，說明如何在 web app 建立、編輯與發佈題目，以及範本、題目列表和 build secret 怎麼使用。

## 建立、編輯與發佈

在 VM 的瀏覽器開啟 `http://127.0.0.1:3000`，以 `WEB_ADMIN_USER` 與 `WEB_ADMIN_PASSWORD` 登入。

1. 建立：填入 slug（小寫字母、數字與 `-`，最長 48 個字元）、名稱並選一個範本，app 會用範本的檔案建立題目。
2. 編輯：修改題目的設定（分類、標籤、說明、分數、flag、protocol、資源上限、服務）與檔案，見[編輯檔案](#編輯檔案)。
3. 發佈：app 會 build 各服務的 image 並推到 `localhost:5000`，然後建立 CTFd 題目，如果之前發佈過，就更新同一個題目。
   - 使用官方 image 的服務（例如 `mariadb:lts`）會複製到 `localhost:5000/challsmith/mirror/<名稱>:<tag>`。
   - 發佈時 build context 裡的檔案權限是 `0644`、資料夾是 `0755`，所以腳本要用 `sh script` 執行，或在 `Dockerfile` 裡 `chmod +x`。
4. 查看發佈 log，裡面有 docker 的輸出。build 或 push 失敗時，發佈會停在那一步，不會動到 CTFd，已發佈的版本維持原樣。

![題目編輯器：題目設定表單與檔案樹](../images/zh-TW/editor.png)

![發佈進度與 log](../images/zh-TW/publish.png)

題目的狀態有 `draft`（從未發佈）、`modified`（上次發佈後有修改）與 `published`。

- 可以在編輯頁修改 slug。改名後題目會顯示為「有未發佈的修改」，重新發佈時會更新 CTFd 上的同一個題目，並改用新的 image 名稱，舊的 image 由清理移除。
- 刪除題目時，它在 CTFd 的題目與 instance 也會一併刪除。
- 如果 CTFd 上的題目被手動刪掉，再發佈時會建立新的題目。
- 每個 instance 的 flag 都放在環境變數 `FLAG`，見[題目 image 怎麼讀 flag](reference.md#題目-image-怎麼讀-flag)。

## 編輯檔案

檔案放在 `services/<service>/` 底下，沒有設定 `image` 的服務會用它的 `Dockerfile` build。可以直接在瀏覽器編輯檔案，也可以把檔案或 `.zip` 上傳到服務的資料夾。

換行符號混用或只有 CR 的檔案，以及不是 UTF-8 的檔案，在編輯器裡是唯讀的，請上傳新檔案來取代。

檔案列表是一棵樹：

- 點資料夾會展開或收合它，同時選取它。
- 勾選方塊可以一次選多個項目，上方的篩選欄可以縮小列表。
- 工具列會對已勾選的項目（沒有勾選時是選取的那一行）改名或搬移、搬移到資料夾、複製、下載（單一檔案直接下載，其他打包成 `.zip`）與刪除。
- 也可以把項目拖曳到資料夾來搬移，或把桌面上的檔案拖曳到資料夾來上傳。
- 搬移或複製的目標已經存在時，系統會先詢問是否覆蓋。

### 共用資料夾

多個服務都需要的檔案放在 `shared/`。在需要的服務勾選「共用資料夾」，build 時就會拿到整份 `shared/`（例如 `COPY shared/app/ /app/`）。

只有用自己的 `Dockerfile` build 的服務能勾選。可以上傳到服務的資料夾，也可以上傳到共用資料夾。

### 掛載另一個服務的資料夾

服務也可以在執行時掛載另一個服務的資料夾。在編輯頁設定「掛載」，或在 `challenge.yml` 寫 `mount: php:/app`（來源服務、冒號、絕對路徑）。

- 內容只放在來源服務的 image，掛載的服務預設會在該路徑以唯讀方式看到。
- 加上 `:rw` 就是讀寫，例如 `mount: php:/app:rw`。編輯頁的模式選單（`ro` 或 `rw`，預設 `ro`）效果相同。`:ro` 可以寫，會存成 `php:/app`，其他模式會被拒絕。
- 只有多 container 題目能用，一個服務只能掛一個來源，來源本身不能再掛載其他服務（不能串接）。
- 每個 instance 各有一份，刪除 instance 時會一併刪除。
- 來源 image 在該路徑沒有內容時，掛載的資料夾一開始是空的。
- 共用資料夾是在 build 時讓每個服務各拿一份，掛載則是在執行時共用同一個資料夾，兩者不同。

來源在執行時寫入的檔案（例如 PHP 上傳的檔案），掛載的服務也看得到，前提是來源的 Dockerfile 把要寫入的資料夾擁有者改成執行的使用者。

只改這個資料夾的擁有者，不要改整個掛載的資料夾，例如 `RUN mkdir -p /app/uploads && chown www-data /app/uploads`。

`nginx-php-db` 的 nginx 會把看得到的每個 `.php` 檔都交給 PHP 執行，所以上傳到那裡的 `.php` 檔也會被執行。如果上傳的檔案不該執行，請在 web 服務的 `default.conf` 擋掉那裡的 `.php`，例如 `location ^~ /uploads/ { location ~ \.php$ { return 403; } }`。

用舊版 `nginx-php-db` 範本建立的題目仍會把網站複製進兩個 image。要改用掛載時，請把 web 的「掛載」設成 `php:/app`，取消勾選 web 的「共用資料夾」，再從 web 的 Dockerfile 移除 `COPY shared/app/ /app/`。

讀寫掛載讓掛載的服務可以寫進來源服務的資料夾，例如 db 服務寫進 php 的網站資料夾。

- 掛載的服務以自己的使用者寫入（官方 MariaDB image 是 `mysql`）。來源 image 裡沒有這個使用者，所以來源的 Dockerfile 要用數字 uid 設定資料夾的擁有者，或開放寫入權限。
- 只開放需要的那個資料夾，做法和上面的上傳資料夾相同。
- 要查 uid，可以執行 `docker run --rm --entrypoint id mariadb:lts -u mysql`。
- 來源服務一律以讀寫方式掛載。
- 讀寫掛載需要重建過的 scenario image。`install.sh` 會重建，清理頁也有重建按鈕。舊的 scenario image 會忽略 `rw`，仍以唯讀方式掛載。

### 等候 container healthy

instance 啟動時，scenario 會在建立 container 之後、產生 instance 連結之前，透過 Docker 檢查每個 container 的健康狀態。單一 container 與多 container 的題目都適用。

- image 有 `HEALTHCHECK` 的 container（包含從 base image 繼承的）會在執行中且仍是 `starting` 時被等候。要關掉繼承來的檢查，請寫 `HEALTHCHECK NONE`。沒有 `HEALTHCHECK` 的 container 不會被等候。
- container 變成 healthy、被 Docker 判定為 unhealthy、已經停止，或讀不到健康狀態時，scenario 就不再等它。達到上限時也不再等。上限在設定頁設定（見[設定頁](#設定頁)），預設是 30 秒，0 代表不等候。
- 連結一律會給，instance 不會因為等候而失敗。連結出現時服務還沒準備好的話，請看[連結出現了，服務卻還沒準備好](troubleshooting.md#連結出現了服務卻還沒準備好)。
- 沒有 `--start-period` 時，Docker 要等一個 `--interval`（預設 30 秒）才做第一次檢查，所以每次啟動都至少要等這麼久，最多等到上限。請像 `nginx-php-db` 範本一樣設定 `--start-period` 與 `--start-interval`。
- 啟動順序不保證。唯一的例外是掛載另一個服務資料夾的服務，它一定在那個服務之後啟動。啟動時就要連其他服務的程式必須自己重試。
- 要有重建過的 scenario image 才會等候。`install.sh` 會重建，清理頁也有重建按鈕。舊的 scenario image 不會等候。

## 設定頁

設定頁（導覽列的「設定」）有三個面板。第一個可以設定 instance 對外 port 的監聽位址：

- `0.0.0.0`（預設，從其他機器例如 Kali 也連得到）。
- `127.0.0.1`（只有這台 VM 連得到）。
- 這台 VM 某張網卡的 IPv4 位址。

頁面會預覽 CTFd 顯示的內容。填入的是特定位址（不是 `0.0.0.0` 或 `127.x`）而且不是偵測到的 VM IP 時，頁面也會提醒。

- 修改只對新的 instance 生效，執行中的 instance 要重新啟動，或題目重新發佈後才會套用。
- 填入特定 IP 的話，VM 匯出後 IP 會改變，每個 instance 都會無法啟動，所以要交給新人的 VM 請用 `0.0.0.0`。
- VM 開機時會偵測自己的 IP（取第一張非 Docker 的網卡）並提供給 chall-manager，監聽位址是 `0.0.0.0` 時 CTFd 就會顯示 `VM-IP:<port>`。沒有偵測到 IP 時，CTFd 會顯示 `VM-IP` 這個佔位字樣，新人要自行代換。
- IP 改變之後（DHCP、換了網路），請重新開機，或執行 `sudo systemctl restart challsmith-boot-reset`，這也會刪除執行中的 instance。

第二個面板「題目預設值」設定之後從範本建立的題目會得到的值，包括 flag 開頭的 flag prefix（預設 `CTF`）、分數（預設 10）與分類（預設 `Lab`），`tcp` 範本也一樣。已經建立的題目維持原本的值，要在各題的編輯頁個別修改。沒有 `flag_prefix` 的 `challenge.yml` 一律視為 `CTF`，要保留舊的 flag，就在檔案裡加上 `flag_prefix: APS`。這只會影響經由 Git 或備份匯入的手寫檔案，challsmith 匯出的檔案一定有 `flag_prefix`。也可以先做一次 Git 匯出，challsmith 會把資料庫裡的 prefix（`APS`）寫進每個匯出的 `challenge.yml`。如果題目存著的 prefix 不符合新規則（英文字母、數字、`_` 與 `-`，長度 1 到 32 個字元），匯出仍然正常，但匯入時會被判定為無效，要先在編輯器修正 prefix。新人首頁寫了 flag 的格式，所以改了預設 prefix 時，也要修改 `infra/ctfd/index.md` 與 `infra/ctfd/index-alpine.md` 裡的 flag 格式（見 [CTFd 首頁](install.md#ctfd-首頁)）。

「instance 啟動」面板可以設定「等候 container healthy 的上限（秒）」，是 0 到 120 的整數，預設 30，0 代表不等候（見[等候 container healthy](#等候-container-healthy)）。存檔後啟動的 instance 就會套用，不必重新發佈。題目重新發佈時，執行中 instance 的原地更新也會套用。

## 題目列表

![題目列表](../images/zh-TW/challenge-list.png)

- 外觀：頂列可以切換語言（`zh-TW` 或 `en`）與主題（`signal`、`zinc`、`midnight`、`canvas` 或 `frost`），兩項選擇都記在 cookie 裡。
- 題目依分類分組，可以用表格或資訊卡顯示（切換鈕在工具列）。可以依分類與狀態篩選，也可以按 `/` 以名稱或 slug 搜尋。
- 順序：拖拉題目的把手，可以在同一個分類內移動，拖拉分類標題則會整組移動。
  - 用鍵盤時，先聚焦把手，按空白鍵拿起，用方向鍵移動，再按空白鍵放下。
  - 新順序會立刻儲存，並寫進 CTFd 中每個已發佈題目的 `position`，所以新人看到的順序也相同。
  - 搜尋或篩選時不能拖拉。
  - 要換題目的分類，請到編輯器修改，題目會移到新分類的最後面。
  - 儲存失敗，或是列表在另一個分頁被改過時，app 會顯示錯誤，並從 CTFd 重新載入順序。
- 一次發佈多題：表格與資訊卡都有勾選框。
  - 「全選」只會勾選目前篩選與搜尋後顯示的題目，改變篩選或搜尋時會清除所有勾選。
  - 「發佈選取的題目」會先跳出確認視窗，顯示要發佈幾題，其中幾題已發佈且沒有修改而會略過。是否略過要等輪到該題時才決定，所以排隊期間修改過的題目還是會發佈。CTFd 上找不到的題目不會略過。
  - 伺服器依畫面上的順序一次發佈一題，某一題失敗就繼續下一題。可以關掉瀏覽器，進度會顯示在列表上方。
  - 「取消剩下的題目」會取消還沒開始的題目，正在發佈的那題會跑完，批次以取消結束。
  - 批次結束後，成功、失敗、略過與取消的題數會一直顯示，直到按「關閉」為止（記在這個瀏覽器）。失敗的題目可以在那裡展開，查看發佈記錄。
  - 同一時間只能有一個批次。批次進行中，編輯頁的單題發佈仍然可用，所以可能同時有兩個建置。還在等待的題目可以刪除，輪到時會略過。題目列表連不上 CTFd 時，「發佈選取的題目」會停用。
  - 批次進行中，即使在兩題之間，清理與重建 scenario 都會被拒絕。
  - api 重新啟動（例如重新開機或重新安裝）時，正在發佈的題目會標成失敗（中斷），其餘的取消，不會自動續跑，要重新勾選再發佈。批次因非預期的錯誤而一直停在進行中時，也是重新啟動 api 來結束它，在那之前新的批次與清理都會被拒絕。
- 新題目排在列表最後面。`order` 是保留字，不能當作 slug。

## 範本

| 範本 | scenario | 內容 |
|---|---|---|
| `php` | single | PHP 8.6 內建 web server，單一 container |
| `nginx-php-db` | multi | nginx、PHP-FPM 與 MariaDB，三個 container，db 帶有 `HEALTHCHECK`，所以連結會等它。請看表格下方的說明。 |
| `nginx-php-mongo` | multi | nginx、帶有 composer 的 PHP-FPM 與 MongoDB，三個 container，db 帶有 `HEALTHCHECK`，所以連結會等它。請看表格下方的說明。 |
| `python-flask` | single | Python 3.15 與 Flask web app，單一 container |
| `node-nextjs` | single | Node.js 26 上的 Next.js 16 App Router app，單一 container |
| `tcp` | single | 以 socat 提供的 TCP 服務，單一 container |

`nginx-php-db` 的說明：

- 網站放在 `shared/app/`，資料庫第一次啟動時執行的 SQL 放在 `shared/db/`。兩個子資料夾都至少要留一個檔案，否則 build 會失敗。
- nginx 會原樣提供 `shared/app/` 底下所有不以 `.php` 結尾的檔案，包含 `.git/`、`.env` 這類以點開頭的檔案，所以上傳前請先移除不想讓新人看到的內容。
- 網站只放在 php 的 image，nginx 在執行時以唯讀方式掛載 php 的 `/app`。
- PHP 在執行時寫入的檔案（例如上傳的檔案）nginx 也能提供，但前提是 PHP 的使用者能寫入那個資料夾（見[掛載另一個服務的資料夾](#掛載另一個服務的資料夾)）。
- php image 用 `docker-php-ext-install` 安裝 PHP extension。設定了 Nexus 時，它需要的 build 工具會從 Nexus 下載。用舊版範本建立的題目仍會從官方來源下載，把它的 php Dockerfile 的第一個 `RUN` 換成 `backend/templates/nginx-php-db/php/Dockerfile` 裡的寫法即可。
- db 的 Dockerfile 帶有 `HEALTHCHECK`，所以 MariaDB 初始化完成，或達到等候上限時，才會出現 instance 連結（見[等候 container healthy](#等候-container-healthy)）。用舊版範本建立的既有題目，在 db 的 Dockerfile 加上這一行並重新發佈後，就會有同樣的等候（`healthcheck.sh` 內建在官方 MariaDB image）：

  ```dockerfile
  HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["healthcheck.sh", "--connect", "--innodb_initialized"]
  ```

`nginx-php-mongo` 的說明：

- PHP 網站與 `composer.json` 放在 `shared/app/`，MongoDB 的初始化腳本放在 `shared/db/`，`shared/db/` 至少要留一個檔案，否則 build 會失敗。`composer.json` 一定要存在，題目不需要任何套件時，留一個只停用 Packagist 的最小檔案即可。
- Packagist 已停用，因為公司 proxy 不支援它。需要的每個套件，不論直接或間接相依，都要列成 GitHub 的 `vcs` repository 並設定 `"no-api": true`，composer 才會只用 `git clone`。範本的 `composer.json` 示範了 `mongodb/mongodb` 與它的三個相依套件。
- 舊 Lab 的 `composer.lock` 可以一起放進 `shared/app/`，lock 過期的警告無害。
- 設了 `GIT_SSL_NO_VERIFY=true` 時，題目應保留自己的 `composer.lock`。composer 會依 lock 檔 checkout 確切的 commit，git 以雜湊值驗證，所以攔截 TLS 的路徑無法換掉程式碼。沒有 lock 檔的話，composer 會直接採用網路回傳的版本。
- composer 只依 `composer.json` 與 `composer.lock` 安裝套件，所以這兩個檔案沒變時，會直接沿用這一步的結果。autoloader 則是之後連同整個網站一起產生，所以用 `classmap` 載入自己資料夾裡的類別也能正常運作，但安裝腳本（例如 `post-install-cmd`）執行時仍看不到網站的檔案。
- 玩家讀不到 `vendor/`、`composer.json`、`composer.lock` 與 `auth.json`（composer 存放 token 的檔案），nginx 對它們回 404，`vendor/` 底下的 `.php` 檔案也一樣。`shared/app/` 底下其他不以 `.php` 結尾的檔案都會原樣提供，包含 `.git/`、`.env` 這類以點開頭的檔案，所以移植舊 Lab 時，請先移除不想讓玩家看到的內容。
- 帳號是 `root`，密碼是 `change-me`，這個帳號建立在 `admin` 資料庫，所以自己寫連線字串時要加上 `authSource=admin`（例如 `mongodb://root:<密碼>@db/app?authSource=admin`）。要改密碼時，db 與 php 兩個服務的 env 要一起改。
- 初始化腳本可以是 `.js` 或 `.sh`。要把 flag 寫進 MongoDB 時，用 `.sh` 讀 `FLAG`。
- db 的 Dockerfile 帶有 `HEALTHCHECK`，所以 instance 連結要等 db healthy 才會出現，或達到等候上限時出現。
- MongoDB 5 以後的版本需要支援 AVX 的 CPU，主機沒有把 AVX 提供給 VM 時，db 無法執行。
- 需要 PHP 8.3 時，把 php Dockerfile 裡兩個 `FROM csftech/php-ext:8.6-fpm-alpine` 一起改成 `8.3`。

## 在自己的 Dockerfile 使用 Nexus

發佈時，每個服務的 build 都會收到五個 BuildKit secret：`nexus_apk`、`pip_conf`、`npmrc`、`goproxy` 與 `gosumdb`。沒有設定 Nexus 時它們是空的，所以同一份 `Dockerfile` 也能用官方來源 build。如何設定 Nexus 見 [Nexus 套件來源](install.md#nexus-套件來源)。

secret 只在對應的 `RUN` 執行期間存在，帳密不會進入 layer、`docker history` 或發佈記錄。要在自己的安裝步驟使用，請照範本的做法，在該行 `RUN` 掛入 secret，並在同一行讓指令讀它：

```dockerfile
# pip
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r requirements.txt
# npm：tmpfs 讓 npm 的 cache 與 log 不留在 image 裡。每個執行 npm 的 RUN（npm ci、npm run build）
# 都要加上，用舊版 node-nextjs 範本建立的題目也一樣。
RUN --mount=type=secret,id=npmrc,required=false,mode=0444 \
    --mount=type=tmpfs,target=/root/.npm \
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

每個 secret 掛載都請保留 `required=false`，讓沒有提供 secret 時 build 照常進行。

檔案形式的掛載另外要保留 `mode=0444`，讓任何 `USER` 都讀得到（像 Go 範例那樣的 `env=` 掛載沒有 mode）。沒有掛入 secret 的步驟會連官方來源，在公司網路內會失敗。

## 題目 container 連得到的範圍

題目 container 沒有外網，也沒有外部 DNS，instance 內的服務名稱（例如 `db`）照常解析。需要下載的東西請放在 build 階段，build 不受限制。執行時需要外網的題目不支援。

reverse shell 要連到 VM 在 NAT 網段的位址（`ip addr` 看得到的 192.168.x.y），或學員電腦在這個網段的位址。bridge 閘道位址（`172.x.0.1`）會被擋。學員在 VM 上用 `nc -lvnp 4444` 這類指令監聽，就接得到 shell。規則見[題目 instance 的防火牆](security.md#題目-instance-的防火牆)。

Alpine 是交付給學員的 VM，上面的 instance 連不到 VM 本身的任何服務，也連不到 VM 位址上任何對外的 port，所以 reverse shell 要連到學員的 Kali。container 經由 VM 的位址與對外 port 連自己的 instance 同樣會被擋，同一個 instance 裡請改用服務名稱，例如 `http://web`。

## 在自己的 Dockerfile 使用公司 proxy

發佈時，每個服務的 build 還會收到三個公司 proxy 的 secret：`https_proxy`、`no_proxy` 與 `git_ssl_no_verify`。如何設定 proxy 見 [proxy](install.md#proxy)。

沒有設定 proxy 時，這三個 secret 都是空的，掛載它們的步驟會直接連線。要像 `nginx-php-mongo` 的 composer 步驟那樣經過 proxy 連到網路，請在該行 `RUN` 掛載全部三個：

```dockerfile
# git 只要看到 GIT_SSL_NO_VERIFY 存在（連空字串也算）就會略過 TLS 檢查，所以只在值為 true 時保留它
RUN --mount=type=secret,id=https_proxy,env=https_proxy,required=false \
    --mount=type=secret,id=no_proxy,env=no_proxy,required=false \
    --mount=type=secret,id=git_ssl_no_verify,env=GIT_SSL_NO_VERIFY,required=false \
    [ "${GIT_SSL_NO_VERIFY:-}" = true ] || unset GIT_SSL_NO_VERIFY; \
    composer install --no-dev --no-interaction --no-progress --prefer-source --optimize-autoloader
```

沒有 `http_proxy` 這個 secret，所以只有 HTTPS 網址會經過 proxy，這類步驟裡的 `http://` 下載仍會直接連線，在公司網路內會失敗。

含帳密的 proxy 網址絕不會交給 build，此時 `https_proxy` secret 是空的，發佈記錄也會說明。因此 proxy 必須能在不需要帳密的情況下使用。其他輸出裡若出現 proxy 的密碼，發佈記錄仍會遮蔽（使用者名稱仍會顯示）。

## 需要 PECL extension 的 PHP 題目

PHP 題目如果需要 PECL extension（redis、mongodb、apcu、imagick）或大量內建 extension，或只是想省掉安裝步驟，可以用 `FROM csftech/php-ext:8.3-fpm-alpine`。

要鎖定修補版時，改用固定 tag，例如 `csftech/php-ext:8.3.37-fpm-alpine3.24`。image 由 [challsmith-base-images](https://github.com/csftech/challsmith-base-images) 建置，在公司內透過公司 proxy 拉取。

- php-fpm 不會幫你設定。如果 PHP 要讀 `FLAG`，必須自己加上 `clear_env = no`，做法同 `nginx-php-db` 範本。
- 8.6 的 image 目前沒有 redis、apcu、imagick，因為它們還無法在 PHP 8.6 上編譯。
