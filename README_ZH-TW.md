[English](README.md) | 繁體中文

# challsmith

challsmith 是 web 題的 CTFd 訓練環境，可以安裝在兩種系統上（見[安裝](docs/zh-TW/install.md)與[交付 VM](docs/zh-TW/release.md)）：

- 在 Ubuntu 26.04 Desktop 上是出題機，出題者在 web app 裡製作題目，再用 CTFd 測試，這台 VM 也可以匯出成 vmdk 發給新人，新人在自己的副本上解題。
- 在 Alpine Linux 上只跑 CTFd，VM 匯出成 OVA 交給學員，學員從自己的 Kali VM 連進來解題。

CTFd 搭配 ctfd-chall-manager plugin，每個題目 instance 都由 chall-manager 在需要時以 Docker container 啟動，並且各自擁有動態 flag。

![web app 裡的題目列表](docs/images/zh-TW/challenge-list.png)

## 功能重點

- 出題者在 `http://127.0.0.1:3000` 的 web app 裡製作題目：選範本、編輯檔案、發佈，由 app 建置 image 並建立 CTFd 題目。
- 支援單一 container 與多 container 的題目，範本有 PHP、nginx 搭配 PHP 和 MariaDB 或 MongoDB、Flask、Next.js 與 TCP 服務。
- 每個 instance 都有各自的動態 flag，新人無法互相抄 flag。
- 所有題目都支援 git 同步、備份與匯入。
- 在公司網路內 build 時，可以選用公司 proxy 與 Nexus 套件來源。
- 防火牆讓新人帳號 `ops` 連不到 container、registry 與 web app，但仍連得到 CTFd 與 instance 的 port。題目 instance 只連得到 192.168.0.0/16（VMware NAT 網段與它後面的 192.168 網路），連不到外網。
- 匯出 VM 給新人之前，只需要執行一次清理。

## 新人看到的畫面

新人登入 CTFd（Ubuntu VM 上是 `http://127.0.0.1:8000`，Alpine VM 則是登入提示上顯示的網址），開啟題目並啟動自己的 instance，CTFd 會顯示要攻擊的位址。CTFd 首頁會告訴他們怎麼使用，文字放在 [`infra/ctfd/index.md`](infra/ctfd/index.md)，Alpine 用的是 [`infra/ctfd/index-alpine.md`](infra/ctfd/index-alpine.md)（[安裝方式](docs/zh-TW/install.md#ctfd-首頁)）。

![CTFd 的題目頁面，顯示 instance 的連線位址](docs/images/zh-TW/ctfd-instance.png)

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

Alpine 上以 root 執行同一個 compose 專案，沒有 `web`、`ops` 與 Burp Suite，CTFd 在 VM 的所有位址上監聽。

各服務如何配合，見 [development.md](docs/zh-TW/development.md)。

## 快速安裝

在能連上網路的 Ubuntu 26.04 Desktop VM 上：

1. 把 repo 複製到 VM，執行 `cp challsmith.env.example challsmith.env` 後編輯。CTFd 管理者的名稱與 email 必填。
2. 執行 `sudo ./install.sh`，可以重複執行。
3. 設定密碼：`sudo passwd aps` 與 `sudo passwd ops`。
4. 開啟 `http://127.0.0.1:8000`（CTFd）與 `http://127.0.0.1:3000`（web app），用管理者帳號登入。

詳細步驟、Alpine 的安裝、公司網路與 Nexus 見 [install.md](docs/zh-TW/install.md)。

## 文件

| 頁面 | 內容 |
|---|---|
| [安裝](docs/zh-TW/install.md) | 在 Ubuntu Desktop 與 Alpine 上安裝、解除安裝、公司網路、Nexus 套件來源 |
| [出題](docs/zh-TW/authoring.md) | 建立、編輯與發佈題目、題目列表、範本、設定頁 |
| [同步](docs/zh-TW/sync.md) | git 匯出與匯入、備份 |
| [交付 VM](docs/zh-TW/release.md) | 匯出 VM 之前的清理，以及 Alpine 上的 `release.sh`、`finalize.sh` 與匯出 OVA |
| [參考](docs/zh-TW/reference.md) | 手動建立題目、flag 如何讀取、`single` 與 `multi` 的鍵 |
| [疑難排解](docs/zh-TW/troubleshooting.md) | 找出錯誤、已知限制 |
| [安全性](docs/zh-TW/security.md) | port、`ops` 防火牆、題目 instance 的防火牆（只連得到 192.168.0.0/16，沒有外網）、Alpine 上禁止連外的防火牆與 AppArmor、web app 登入、隔離 |
| [開發](docs/zh-TW/development.md) | 服務、scenario、測試、文件檢查 |
