# nginx-php-mongo 範本與 composer 支援

## 目的

使用者正在把舊 Lab 移植成容器題目，其中有幾題用 PHP 搭配 MongoDB，並用 composer 管理 PHP 套件。現有範本沒有 MongoDB，也沒有 composer。公司的代理伺服器不支援 Packagist，composer 拿不到套件的版本資訊，所以範本要預設停用 Packagist，改從 GitHub 取得套件。

## 使用者已決定的事（2026-12-12）

- 採方案一：新增範本 `nginx-php-mongo`，內含 nginx、PHP-FPM 與 MongoDB，composer 內建在範本裡，`nginx-php-db` 不動。
- 範本裡的 composer 預設停用 Packagist，範例示範從 GitHub 取得套件。
- composer 透過公司代理伺服器連 GitHub。使用者的說法是「可直接利用公司 proxy，只是目前似乎沒有傳 git proxy 進去」。
- PHP 預設用 8.6。
- MongoDB 預設要帳密。
- 2026-12-13：使用者問為什麼用 8.x 而不是 9.x，並要求評估後替換。MongoDB 9.0 已經推出，驗證後改用 `mongo:9`（見下方驗證結果）。
- composer 只用 git clone，不用 GitHub API。API 下載需要 composer 自己處理被攔截的 TLS，匿名使用還有每小時 60 次的上限，公司共用一個對外 IP 很容易用完。
- 安裝套件的 stage 用和執行時相同的 php-ext 映像。
- 實作完成後要做資安檢查，範圍是代理伺服器 secret 的傳遞、發佈記錄的遮蔽，以及 nginx 擋 `vendor/` 與 composer 檔案的規則（範圍由我提議，使用者同意做檢查）。

## 現況與驗證結果

- 發佈時的 image build 目前刻意不經公司代理伺服器，`RUN` 步驟只能從 Nexus 取得 apk、pip、npm 與 Go 套件（`docs/en/install.md`「The proxy」一節）。代理伺服器只用在 docker client 取得 registry token、CTFd 外掛的 `git clone` 與 web app 的 Git 同步。
- 公司代理伺服器會攔截 TLS，所以 CTFd 外掛的 clone 搭配 `GIT_SSL_NO_VERIFY`。git 只要看到這個變數存在就跳過 TLS 檢查，連空字串也算，`infra/ctfd/Dockerfile` 因此只在值為 `true` 時保留它。
- 2026-12-12 在 dev VM 上驗證過以下幾點：
  - `csftech/php-ext` 的 8.3 與 8.6 都有 mongodb 擴充 2.5.8 與 unzip，沒有 git 與 composer。composer 官方映像 `composer:2` 是 Composer 2.11.3，內含 git。
  - `mongodb/mongodb` 2.5.2 相依的套件只有 `psr/log`、`symfony/polyfill-php84` 與 `symfony/polyfill-php85`。停用 Packagist、四個套件都列成 GitHub 的 vcs repository 並設定 `"no-api": true` 時，`composer install --prefer-source` 只用 git clone，11 秒裝完，`MongoDB\Client` 可以載入。
  - 有 `composer.lock` 時只要 2 秒。composer.json 因為停用 Packagist 而跟 lock 的雜湊不同，只會出現 lock 過期的警告，安裝照常完成。
  - `mongo:8` 與 `mongo:9`（9.0.9，2026-12-13 驗證）初始化期間，執行初始化腳本的臨時 mongod 只聽 `127.0.0.1`，正式啟動後才聽所有位址。用容器 IP 連線，在初始化完成前都會失敗，完成後才成功，此時初始化寫入的資料已經存在。

## 做法

### 範本結構

`backend/templates/nginx-php-mongo/`，結構比照 `nginx-php-db`：

| 檔案 | 內容 |
|---|---|
| `template.yml` | `scenario: multi`、`protocol: http`、`instance.memory: 512m`。服務：`web`（port 80、`entry: true`、`mount: php:/app`），`php`（`shared: true`、`env: {DB_PASSWORD: change-me}`），`db`（`shared: true`、`env: {MONGO_INITDB_ROOT_USERNAME: root, MONGO_INITDB_ROOT_PASSWORD: change-me, MONGO_INITDB_DATABASE: app}`）。 |
| `web/Dockerfile`、`web/default.conf` | nginx，同 `nginx-php-db`，另外不提供 `vendor/` 與 composer 檔案（見下文）。 |
| `php/Dockerfile`、`php/entrypoint.sh` | 兩個 stage：先裝 composer 套件，再做成執行用的 PHP-FPM image。entrypoint 同 `nginx-php-db`，把 `FLAG` 寫進 `/flag.txt`。 |
| `db/Dockerfile`、`db/healthcheck.sh` | `mongo:9`，加上初始化腳本與健康檢查。 |
| `shared/app/index.php` | 範例頁面：用 `MongoDB\Client` 以 `root` 與 `DB_PASSWORD` 連 `mongodb://db:27017`（`authSource` 為 `admin`），列出 `app.notes` 的內容。 |
| `shared/app/composer.json` | 停用 Packagist，四個 GitHub repository，`require` 為 `"mongodb/mongodb": "^2.5"`。 |
| `shared/db/init.js` | 在 `app.notes` 寫入一筆範例資料。 |

### composer 步驟

php 的 Dockerfile 分兩個 stage，兩個都用同一個 `csftech/php-ext:8.6-fpm-alpine`，讓 composer 依執行時的 PHP 版本與擴充挑選套件版本：

1. vendor stage：從具名 stage `FROM composer:2 AS composer` 複製 composer 執行檔（寫在 `FROM` 那行，清除映像時才會保留 `composer:2`），用 Nexus 的 apk 來源安裝 git（寫法同 `tcp` 範本）。再複製 `shared/app/composer.json` 與存在時的 `composer.lock`，執行 `composer install --no-dev --no-interaction --no-progress --prefer-source --no-autoloader`，完成後刪掉 `vendor/` 底下所有 `.git` 資料夾。接著把整個 `shared/app/` 複製到另一個資料夾，換上剛裝好的 `vendor/`（出題者上傳的 `vendor/` 不會用到），在那裡以 `RUN --network=none` 執行 `composer dump-autoload --no-dev --optimize --no-interaction`。這一步看得到網站自己的檔案，所以 `composer.json` 的 `autoload` 用 `classmap` 掃描網站的資料夾也沒問題。它不掛載 secret，也不連網路。
2. 執行 stage：設定 php-fpm 的 `clear_env = no`（同 `nginx-php-db`），複製 entrypoint、`shared/app/`，以及 vendor stage 產生過 autoloader 的那份 `vendor/`。composer 產生的 autoload 檔案從自己所在的位置推算路徑，所以專案根目錄換成 `/app` 也能運作。

`composer.json` 一定要存在，不需要任何套件的題目，留一個只停用 Packagist 的最小檔案即可，安裝時不連網路，最後只會產生 `vendor/autoload.php`。安裝套件的那一層只在 composer.json 或 lock 改變時重做，只改 PHP 程式的重新發佈會沿用這一層的快取，只重跑離線產生 autoloader 的那一步，不會再連 GitHub。

### 公司代理伺服器的 BuildKit secret

發佈時每個服務的 build 多帶三個 secret，沒有設定時是空檔案，和 Nexus 的 secret 一樣：

| secret | 內容 |
|---|---|
| `https_proxy` | `challsmith.env` 的 `HTTPS_PROXY`（api 已經有的 `UPSTREAM_HTTPS_PROXY`） |
| `no_proxy` | `NO_PROXY`（`UPSTREAM_NO_PROXY`） |
| `git_ssl_no_verify` | `GIT_SSL_NO_VERIFY` 為 `true` 時是 `true`，否則是空的 |

- compose 要把 `GIT_SSL_NO_VERIFY` 傳給 api，api 的設定多讀這一項。
- 範本的 composer 步驟用 `env=` 掛載這三個 secret，開頭先執行 `[ "${GIT_SSL_NO_VERIFY:-}" = true ] || unset GIT_SSL_NO_VERIFY`。
- 代理伺服器網址如果含帳密，發佈記錄要把它遮蔽，做法比照現有的 Nexus 帳密遮蔽。
- templates-smoke 也帶同樣的 secret，與發佈一致。

### MongoDB 服務

- `FROM mongo:9`，`COPY shared/db/ /docker-entrypoint-initdb.d/`。初始化腳本可以是 `.js` 或 `.sh`，`.js` 預設連到 `MONGO_INITDB_DATABASE`（`app`）。
- 預設啟用認證，比照 `nginx-php-db` 的 MariaDB：db 服務以 `MONGO_INITDB_ROOT_USERNAME`（`root`）與 `MONGO_INITDB_ROOT_PASSWORD`（`change-me`）建立管理帳號，php 服務從 `DB_PASSWORD` 讀同一個密碼，連線時指定 `authSource` 為 `admin`。改密碼時兩個服務的值要一起改，文件要寫出來。
- 初始化腳本由 entrypoint 以這個管理帳號執行，所以 `init.js` 可以直接寫入 `app`。
- `HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3`，執行 `healthcheck.sh`：用 bash 對 `hostname -i` 的第一個非 loopback 位址的 27017 埠做 TCP 連線，連得上才算成功，因此不需要登入，也不必帶帳密。不用 mongosh，是因為它在 0.5 CPU 下每次探測約耗 2 秒，而且 Docker 逾時只會殺掉 shell，mongosh 子行程會繼續跑。初始化期間只聽 `127.0.0.1`，所以 instance 的連結會等到初始化完成才出現，搭配 PR #28 的等候機制。

### nginx

`default.conf` 同 `nginx-php-db`，另外加兩條規則，讓玩家讀不到 composer 的內容：

- `location ^~ /vendor/ { return 404; }`：用 `^~` 讓 `vendor/` 底下的 `.php` 也不會交給 PHP 執行。
- `location ~ ^/(composer\.json|composer\.lock|auth\.json)$ { return 404; }`：`auth.json` 是 composer 存放 token 的檔案。

## 出題者的使用方式

- 從 `nginx-php-mongo` 建立題目，PHP 程式放在 `shared/app/`，MongoDB 初始化腳本放在 `shared/db/`。
- 需要其他套件時，在 `composer.json` 的 `require` 加上套件，並把它和每一個間接相依的套件都加成 GitHub 的 vcs repository（`"no-api": true`）。從舊 Lab 帶來的 `composer.lock` 可以一起放進 `shared/app/`，lock 裡已經記錄了每個套件的 GitHub 位址，安裝最快。
- 舊 Lab 的 `composer.json` 如果用 `classmap` 載入網站自己資料夾裡的類別，可以直接沿用，因為 autoloader 是在看得到整個網站時才產生。安裝腳本（例如 `post-install-cmd`）則在安裝套件那一步執行，仍然看不到網站的程式。
- flag 要寫進 MongoDB 時，用 `shared/db/` 裡的 `.sh` 讀 `FLAG`，和 `nginx-php-db` 的做法相同。

## 安全

- 公司代理伺服器只進到有掛載這些 secret 的 build 步驟。執行中的題目容器照舊完全拿不到，只會得到空的 proxy 變數，以及設為 `*` 的 `NO_PROXY` 與 `no_proxy`。題目容器拿不到 proxy 設定，但 instance 的網路不會過濾流量，知道 proxy 位址的題目仍然連得上去，能擋住它使用 proxy 的是 proxy 本身的登入，`docs/en/install.md` 已照此說明。
- 任何題目的 Dockerfile 都能掛載這些 secret，因此 build 時可以經代理伺服器連上外部網路。題目內容會從 web app 的管理員直接進到 build，也會經由 Git 同步與備份匯入，從控制這些來源的人進到 build，文件要寫清楚。
- secret 不會進到映像層、`docker history` 或 build 快取的 metadata，比 CTFd 外掛用的 build arg 安全。代理伺服器網址如果含帳密，就絕不交給題目 build，`https_proxy` secret 會是空的，發佈記錄會說明一次，所以 build 步驟讀不到帳密。

## 文件（中英文）

- install：「The proxy」一節改寫，說明 build 只有掛載這三個 secret 的步驟才會經過代理伺服器，以及它們的用途。
- authoring：範本表格加上 `nginx-php-mongo`，並加一段說明：composer、停用 Packagist 與列出所有相依套件、lock 的用法、不提供 `vendor/`、MongoDB 初始化、認證的開法、`FLAG`、`composer.json` 必須存在。另外在「Using Nexus in your own Dockerfile」旁加一段，說明自己的 Dockerfile 怎麼掛載代理伺服器的 secret。
- security：補上 build 使用代理伺服器的說明。

## 測試與驗收

- 後端：範本清單包含新範本，instantiate 的往返測試涵蓋它。三個代理伺服器 secret 的內容要測：`GIT_SSL_NO_VERIFY` 不是 `true` 時為空，沒有設定代理伺服器時為空。發佈記錄要能遮蔽代理伺服器網址裡的帳密。
- templates-smoke：建立並啟動新範本，確認 db 變成 healthy、首頁回 200 且顯示初始化資料、`/vendor/autoload.php`、`/composer.json` 與 `/auth.json` 回 404。建置時另外在範本的 `composer.json` 加上以 `classmap` 掃描網站 `lib/` 資料夾的 `autoload`，再放一個使用其中類別的頁面，確認它回傳預期的文字，並放一個假的 `auth.json`，證明 404 不是因為檔案不存在。
- e2e：比照 `nginx-php-db` 的前例，新增一項測試：從新範本建立並發佈題目，啟動 instance，連結出現的當下頁面就能讀到 MongoDB 的初始化資料。
- 代理伺服器的實際路徑：dev VM 可以直接上網，上面的測試只涵蓋「沒有代理伺服器」的情況，所以另外在 VM 上做一次手動驗收。啟動一個會攔截 TLS、需要登入的代理伺服器容器（mitmproxy），用指向它的三個 secret 手動 build 新範本的 php 服務。要確認三件事：
  - composer 經它成功安裝。
  - 它的記錄裡看得到 github.com。
  - 不帶 `GIT_SSL_NO_VERIFY` 時，build 會因為 TLS 檢查失敗，證明沒有預設跳過檢查。

  VM 安裝本身的代理伺服器設定不動。
- 使用者在公司環境發佈一次新範本的題目，做最後確認。
- 資安檢查：實作與驗收完成後，對整個分支做一次資安檢查，涵蓋「使用者已決定的事」列出的範圍，發現的問題修正後才開 PR。

## 不做

- 不修改 `nginx-php-db`，也不在其他 PHP 範本加 composer。文件會說明要自己加 composer 時，可以照搬新範本的寫法。
- 不提供 Packagist 鏡像或 Nexus 的 composer 來源。
- composer 只走 git clone，不使用 GitHub API 下載 zip。

## 我做的決定

- PHP 映像用 `csftech/php-ext:8.6-fpm-alpine`。舊程式需要 8.3 時，把兩個 stage 的 `FROM` 一起改掉即可，文件會寫出來。
- 安裝套件的 stage 不直接用 `composer:2`，因為它是 PHP 8.5、沒有 mongodb 擴充，挑選的套件版本可能和執行環境不合。
- 代理伺服器的實際路徑用 VM 上的 mitmproxy 容器手動驗收，不修改 VM 安裝本身的代理伺服器設定。
- MongoDB 的帳號名稱與密碼比照 MariaDB 範本，用 `root` 與 `change-me`。

## 留給實作者決定的

- `healthcheck.sh` 與 composer 那一步的實際寫法，只要符合上述行為。
- 寫入代理伺服器 secret 的程式放在哪個模組，以及要不要和 Nexus secret 共用寫檔的程式。
- 範例頁面與範例資料的內容。
