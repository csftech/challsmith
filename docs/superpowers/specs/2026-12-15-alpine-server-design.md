# 伺服器版與 Alpine 支援

## 目的

challsmith 目前只能裝在 Ubuntu 26.04 Desktop：出題者與學員都在 VM 裡操作，所以有 `aps`、`ops` 兩個帳號、Burp Suite 與 Firefox policy。使用者要多一種交付方式，以 Alpine 作為 production release：出題者把題目匯入、發佈、清理之後匯出 OVA，學員匯入 OVA、開機，從主控台看到 CTFd 網址，再從自己的 Kali VM 連 CTFd 與題目。這台 VM 沒有圖形介面，也沒有人在上面出題，OVA 要盡可能小。

## 使用者已決定的事（2026-12-14 至 12-15）

- `install.sh` 自動分辨 Ubuntu Desktop 與 Alpine。Ubuntu 加 `--server` 時，裝成和 Alpine 相同的內容。
- 伺服器版不需要 `ops`，也不需要 `aps`，一律用 root。不裝 Burp Suite，不寫 Firefox policy。
- 伺服器版不裝 web 出題介面，只留 api（方案一）。
- 防火牆限制大體相同：外部（Kali）連得到 CTFd 與題目，連不到 3000 port，題目 instance 不能連外網，reverse shell 只能到 192.168.0.0/16。使用者強調 instance 的隔離務必確實。
- Alpine 不安裝 bash，腳本維持 sh。
- 新增一支全自動腳本 `release.sh`：匯入題目、全部發佈、回報每題狀態、確認都發佈成功後執行清理，最後印出簡潔的摘要。來源同時支援備份檔（tar.gz）與 Git（方案三）。
- 清理要依版本調整，Alpine 上清掉主機的 apk cache，並盡量縮小 OVA。
- 題目的 image 只留 registry 那一份，本機副本在清理時刪除。
- 清理時移除出題用的資料庫（連同 api）。
- Alpine 安裝時自動啟用 AppArmor（方案一）。
- 開機後主控台要顯示 IP 或 CTFd 網址。
- `install.sh` 下載 Pulumi plugin 的兩行 `curl -fL --retry` 加上 `-k`，但只在 `challsmith.env` 的 `GIT_SSL_NO_VERIFY` 剛好是 `true` 時才加（12 月 15 日決定，原本的要求是一律加）。
- image 調整：`node:26.13.1-alpine3.24` 改 `node:26-alpine`，`mariadb:11` 改 `mariadb:lts`，`alpine:3.24` 改 `alpine:latest`，`alpine/git:v2.47.2` 改 `alpine/git:latest`。其中 CTFd 的資料庫後來發現不能換（見「第一個 PR」），這是我的決定，已告知使用者。
- 分成三個 PR 依序進行。
- 相關文件一併更新。

## 現況與驗證結果

2026-12-15 在兩台開發 VM 上確認：

- Alpine VM 是 3.25、核心 7.3.8-virt、UEFI 加 GRUB，全新安裝只有 63 個套件，沒有 bash、sudo、python3、curl、rsync、nft。community 套件庫預設關閉，Docker 29.10.2（和 Ubuntu VM 同版）、compose、buildx、nftables、apparmor 都在套件庫裡，其中 Docker 在 community。
- nftables 規則需要的核心模組（`nft_fib_inet`、`nft_ct`、`nft_reject_inet` 等）都存在。
- Ubuntu 的 dash 與 Alpine 的 busybox ash 都支援 `set -o pipefail` 與 `local`。`install.sh` 用 dash 解析只在第 219 行的陣列失敗，`uninstall.sh` 兩邊都通過語法檢查。bash 專屬的寫法共五處：`BASH_SOURCE`、`+=`、兩行陣列、`read -p`。
- `infra/boot/host-ip.sh` 用的 `ip -4 -o addr` 在 busybox 上輸出格式相同，可以直接用。
- AppArmor 試做成功：`apk add apparmor`，把核心 `CONFIG_LSM` 的清單加上 `apparmor` 寫成 `lsm=` 加進 `/etc/default/grub` 的 `GRUB_CMDLINE_LINUX_DEFAULT`，執行 `grub-mkconfig -o /boot/grub/grub.cfg`，重開機。之後 `docker info` 的安全選項與 Ubuntu 相同（apparmor、seccomp、cgroupns），容器行程的標籤是 `docker-default (enforce)`，帶 `SYS_ADMIN` 的容器掛載 tmpfs 被拒絕。不需要啟用 apparmor 的 OpenRC 服務，Docker 自己載入設定檔。
- 第一次重開機後 docker 沒有自動啟動，原因是 OpenRC 沿用了過期的相依快取（VM 有時間在未來的檔案）。執行 `rc-update -u` 之後正常，所以安裝程式每次都要執行它。
- Alpine 的 docker 服務 `need sysfs cgroups net`、`after firewall`，log 在 `/var/log/docker.log`。
- Alpine VM 的虛擬磁碟不支援 discard（`discard_max_bytes` 為 0），有 4 GB 的 swap 分割區，所以縮小 OVA 只能靠填零。
- Ubuntu VM 上的用量：image 共 3.8 GB（chall-manager 904 MB、CTFd 703 MB、MariaDB 468 MB、PostgreSQL 452 MB、web 360 MB、api 357 MB），build cache 3.45 GB，容器 log 292 MB。
- `mariadb:lts` 目前是 12.3，和 `mariadb:12` 同一個 digest。`alpine:latest` 是 3.25。
- CTFd 3.8.9 無法在全新的 MariaDB 12.3 資料庫上初始化。12 月 15 日在 Ubuntu VM 用拋棄式的容器實測，migration `b295b033364d` 執行 `ALTER TABLE awards DROP FOREIGN KEY awards_ibfk_1` 時失敗（錯誤 1091）。MariaDB 12 把自動產生的外鍵名稱從 `<table>_ibfk_<n>` 改成 `1`、`2`，在那個資料庫裡建表確認過。同樣的做法換成 `mariadb:11`（11.8.10）就成功，18 秒內建好 27 張表並完成初始設定。

## 做法

合理的做法只有一種：兩個系統共用同一支 `install.sh`，和作業系統有關的動作集中到各自的函式庫，差異不散在主流程裡。考慮過但不採用的有三種。替 Alpine 另寫一支安裝腳本，兩份流程會各自演化，每個修正要改兩次。把差異全部用條件分支寫在 `install.sh` 裡，三百多行的腳本會到處是系統判斷。`release.sh` 全部用 shell 實作，等於把匯入與發佈的邏輯重寫一份。使用者同意分三個 PR。

### 第一個 PR：image 調整與 curl

- 依上面的清單改 image，repo 裡所有出現的地方一起改：Dockerfile、`infra/compose.yaml`、範本、測試、介面的範例文字（`frontend/messages/*.json`）與文件。
- CTFd 的資料庫（compose 的 `ctfd-db`）例外，維持 `mariadb:11`，原因見上面的驗證結果。它是 11.8 LTS 這條線，支援到 2028 年 6 月，會跟著小版本更新，不會跨大版本，所以不需要 `MARIADB_AUTO_UPGRADE`。compose 裡用註解寫明原因。等 CTFd 支援 MariaDB 12 再換。
- `nginx-php-db` 範本的資料庫是題目自己的，和 CTFd 無關，照使用者的要求改用 `mariadb:lts`，用範本的 smoke 測試與 e2e 確認它在 12.3 上正常。代價是 Desktop 版的 VM 上會有兩個 MariaDB image。
- `fetch_verified` 的兩行 `curl` 在 `GIT_SSL_NO_VERIFY` 剛好是 `true` 時加上 `-k`，其他情況照舊驗證 TLS 憑證。這個設定原本就代表「proxy 使用自己的憑證」，所以沿用它，不另外新增設定。註解與文件要寫明：略過憑證檢查時，checksum 檔也是以同樣方式下載的，這項檢查只防檔案損毀。這個 plugin 在 chall-manager 裡等同 root 權限，所以沒有這種 proxy 的環境要維持憑證檢查。

### 第二個 PR：安裝腳本改成 sh，行為不變

- `install.sh`、`uninstall.sh` 改為 `#!/bin/sh`，在 dash 與 busybox ash 都要能執行。陣列改用位置參數，其餘改成標準寫法。
- rsync 改用 `tar` 管線複製，`frontend/` 與 `backend/` 維持「完全同步」的語意（先清掉目的地再複製）。envsubst 改用 awk 讀環境變數替換。Ubuntu 不再安裝 `rsync` 與 `gettext-base`。
- 產生密碼的 `openssl rand -hex` 改讀 `/dev/urandom`（例如 `od -An -N32 -tx1`），因為 Alpine 的套件清單沒有 openssl，不能假設它存在。輸出的格式與長度不變。
- 複製時排除 `challsmith.env`，新的 env 檔在暫存檔組好後用 `mv` 一次換上，不再有「已覆蓋、密碼還沒補回」的空窗（審查報告第 5 項，因為改寫同一段所以一起做，這是我的決定）。
- 作業系統相關的動作抽到 `infra/os/ubuntu.sh`，由 `install.sh` 依 `/etc/os-release` 載入：安裝套件、Docker daemon 的 proxy 設定、註冊與啟動開機服務、重新啟動 Docker、建立帳號。函式的切法留給實作者，原則是主流程不出現 `apt-get` 或 `systemctl`。
- 驗收標準：Desktop 版就地安裝後，`/opt/challsmith` 與現在逐檔相同、服務與防火牆狀態相同、e2e 全過。`tests/ops-isolation.sh` 只在 Desktop 版使用，維持 bash。
- 第一個 PR 新增的 `tests/fetch-verified-test.sh` 用 `bash -c` 執行從 `install.sh` 取出的 `fetch_verified`，這個 PR 要改成用 `sh`，並在 dash 與 busybox ash 各跑一次。它用前後各有一個空白的 `-k` 判斷有沒有略過憑證檢查，改寫那兩行 `curl` 時要留意。

### 第三個 PR：伺服器版與 Alpine

#### 版本

- 版本有兩種：`desktop` 與 `server`。Alpine 一律是 `server`。Ubuntu 預設 `desktop`，`--server` 是 `server`。
- 安裝後寫入 `/etc/challsmith/edition`。重新執行時以這個檔案為準，旗標與它矛盾就停止並說明要先 `uninstall.sh`。
- 伺服器版沒有 `aps` 與 `ops`，`/opt/challsmith` 屬於 root（750），compose 由 root 執行。現在的 `sudo -u aps` 包成一個「以擁有者執行」的函式，伺服器版直接執行。Ubuntu `--server` 也用 root，內容和 Alpine 一致。

#### Alpine 的安裝

- 新增 `infra/os/alpine.sh`。`install.sh` 在 Alpine 上以 busybox sh 執行，不安裝 bash、sudo、shadow。
- 打開 community 套件庫（取消既有那一行的註解，沒有就依 main 那一行推出），安裝 `docker docker-cli-compose docker-cli-buildx nftables apparmor curl`。`apparmor` 相依 python3，所以安裝程式現有的三個 Python 工具照用。
- 安裝程式自己加裝的套件記在 `/etc/challsmith/installed-packages`，供清理與解除安裝使用。
- proxy：apk 讀環境變數即可。Docker daemon 的 proxy 寫在 `/etc/conf.d/docker`（或它會讀的 `/etc/profile.d/proxy.sh`），由實作者選一種並確認 daemon 拿得到。
- AppArmor：照試做的步驟。`/etc/default/grub` 不存在（例如 extlinux）時只顯示警告與手動步驟。`lsm=` 已存在就不動。修改前備份。安裝結束時若 AppArmor 尚未生效，明確提示要重開機。
- OpenRC 服務放在 `infra/openrc/`：instance 防火牆、伺服器防火牆、開機重設。每次安裝結尾執行 `rc-update -u`。
- 防火牆與 Docker 的關係要和 systemd 版一致（出自 `2026-12-13-instance-egress-design.md`），共三點。第一，開機時規則在 Docker 之前載入。第二，重新載入規則不會重新啟動 Docker，所以重複安裝時直接用 `nft -f` 載入，不重啟防火牆服務，也不用會連帶重啟 docker 的 `need` 相依。第三，Docker 每次啟動都確認規則表存在，不存在就不啟動。第三點在 OpenRC 上沒有 drop-in 可用，建議的做法是在 `/etc/conf.d/docker` 把 `DOCKERD_BINARY` 指向一支包裝腳本，先檢查規則表再 `exec /usr/bin/dockerd`，不修改套件的 init 腳本。這個做法要先在 VM 上確認可行。
- 這幾項 OpenRC 行為要在 VM 上實測：規則表不存在時 docker 不啟動、重新載入規則時 docker 不重啟、重新啟動 docker 會再跑一次開機重設、重開機後全部自動啟動。

#### compose

- 維持一個 `infra/compose.yaml`。`web` 放進 `desktop` profile，只有 Desktop 版啟用。
- CTFd 的 port 改成 `${CTFD_BIND:-127.0.0.1}:8000:8000`，伺服器版在安裝後的 env 檔寫入 `0.0.0.0`。
- api 收到版本（環境變數），清理規則依它決定。
- profile 用 `COMPOSE_PROFILES` 寫在 env 檔還是用 `--profile` 旗標，由實作者確認哪一種對 `cleanup.sh`、手動的 `docker compose -p challsmith` 指令都有效。Desktop 版現有的指令不能因此少了 web。

#### 防火牆

- instance 防火牆（`inet challsmith_instances`）兩個版本共用同一份規則檔，不改。
- 伺服器版多一張表 `inet challsmith_server`，放在 `infra/firewall/server-firewall.nft`，要求如下：
  1. instance 不能連 VM 本身的服務（例如 sshd），回應封包除外。Desktop 版允許連 VM 的 192.168 位址，是為了讓學員在 VM 上接 reverse shell，伺服器版的監聽在 Kali 上。instance 連 192.168.0.0/16 的其他主機照舊放行。
     例外是 VM 位址上題目對外的 port，要和 Desktop 版一樣連得到，否則「題目裡的 bot 造訪玩家給的對外網址」這類題目在伺服器版會壞掉。連別的 instance 的對外 port 會經 DNAT 走 forward，不受這條規則影響。連自己的對外 port 不經 DNAT，而是進到主機上的 docker-proxy，所以送往主機的規則要放行 Docker 配發對外 port 的範圍（Linux 預設的 32768 到 60999），其餘一律拒絕。這是我的決定：這些 port 本來就對整個網段公開，放行不會多給 instance 任何能力。
  2. 從外部介面進來的連線到不了 registry（5000）、3000，以及平台容器的位址（api、chall-manager、redis、資料庫）。
  3. 外部連 CTFd 的 8000 與題目對外的 port 必須照常，包含容器 port 剛好是 3000 或 5000 的題目（這類連線經 DNAT 走 forward，不能被第 2 點誤擋，可用 `ct status dnat` 或撥出的 port 判斷）。
- 這張表同樣由開機服務在 Docker 之前載入，載入失敗 Docker 不啟動。
- 伺服器版沒有 ops 防火牆。

#### 開機訊息與 CTFd 首頁

- 開機服務在偵測到 IP 之後改寫 `/etc/issue` 與 `/etc/motd`，主控台登入前看得到，內容大致是：

  ```
  challsmith
  CTFd: http://192.168.56.20:8000
  ```

  偵測不到 IP 時，提示用 `ip -4 addr` 查。改寫時保留系統原本的內容，只換掉自己的區塊。DHCP 之後換了 IP 不會即時更新，重開機才會，文件要寫明。
- 伺服器版用另一份 CTFd 首頁 `infra/ctfd/index-server.md`：從 Kali 用 VM 的 IP 開 CTFd，不提 VM 內的瀏覽器與 Burp。

#### 開機重設 instance

- 伺服器版清理後沒有 api，所以伺服器版的開機重設一律不經過 api（清理前後同一條路）：主機腳本透過 CTFd 容器（`docker compose exec ctfd python3`，image 裡有 requests）呼叫 chall-manager 的 `GET /api/v1/challenge` 與 `DELETE /api/v1/instance/...`，再由主機刪除 `challenge-*` 的容器、volume、網路，順序與重試方式比照現有的 `reset-instances.sh`。
- `cleanup.sh --instances-only` 在伺服器版走這支腳本。Desktop 版完全不變。
- 這是我的決定。替代做法是保留 api 與資料庫，使用者已選擇移除。

#### release.sh

- 裝在 `/opt/challsmith/release.sh`，是 sh 包裝，實際工作在 api 容器的 `python -m app.cli.release`，重用 `sync_service`、`publish_batch_service`、`cleanup_service`。兩個版本都能用。
- 用法：

  ```
  release.sh [--yes] [--no-cleanup] <備份檔.tar.gz>
  release.sh [--yes] [--no-cleanup] --git <網址> [--branch main] [--dir challenges] [--username 名稱]
  ```

- 備份檔由標準輸入送進容器。Git 的 token 從環境變數 `CHALLSMITH_GIT_TOKEN` 讀，沒有設定而且在終端機上就提示輸入（不回顯）。token 不寫進資料庫的 Git 設定，clone 用的目錄結束後刪除，不能留在會被匯出的 volume 裡。
- 匯入：來源一律覆蓋 VM 上的版本，衝突不詢問。格式不合法的題目略過並算失敗。VM 上有、來源沒有的題目不刪除，摘要裡提醒。
- 匯入上限改成每題各自計算（2000 個檔案、100 MiB），整批另設總上限（我的決定：20000 個檔案、解開後 512 MiB）。web 的備份還原與 Git 匯入走同一段程式，一併受惠（審查報告第 2 項），web 上傳的壓縮檔上限維持 100 MiB，`release.sh` 的壓縮檔上限是 512 MiB。匯入的內容整包放在記憶體裡，尖峰大約是解開後大小的兩到三倍，所以 `release.sh` 不經過 web 用的預覽暫存，讀入、檢查、寫入之後就釋放。文件要寫明這個上限與記憶體的關係。
- 題目順序（使用者 12 月 15 日選定）：備份與 Git 目前都不帶順序，`challenge.yml` 沒有順序欄位，匯入時依 slug 的字母順序給位置，伺服器版又沒有 web 可以拖曳。所以備份與 Git 匯出多帶一個順序檔 `order.txt`，放在題目資料夾的上一層（備份裡是 `challenges/order.txt`，Git 裡是設定的資料夾底下），內容是一行一個 slug，依題目列表的順序。匯入之後依它排列：清單裡的題目照清單的順序排在前面，不在清單裡的維持原本的相對順序排在後面，再依分類歸組（現有的規則要求同一個分類的題目相鄰）。`release.sh` 與 web 的匯入（備份還原、Git 匯入）都這樣做，所以 Desktop 版把備份還原到新 VM 時順序也會回來。來源沒有順序檔時（舊版產生的備份）行為和現在一樣。代價是新版產生的備份多了這個檔案，舊版的 challsmith 會拒絕匯入，文件要寫明。
- 發佈：對 VM 上全部的題目建立一個批次，用現有的批次發佈執行，每題結束印一行（序號、slug、結果、秒數）。沒變的題目是 `up to date`。來源裡還是草稿的題目也會發佈，因為使用者的要求是全數發佈，不想上線的題目不要放進來源，文件要寫明。
- 等候上限與監聽位址在 Desktop 版由設定頁寫入 `/etc/challsmith/net/`，不在備份或 Git 裡。伺服器版沒有設定頁，使用預設值（30 秒、`0.0.0.0`），要改的話直接編輯那兩個檔案，文件要寫明做法。
- 任何一題匯入或發佈失敗：印出該題發佈 log 的最後幾行，不清理，結束碼 1。全部成功才清理（`--no-cleanup` 可跳過）。
- 開始前列出要做的事並確認一次，`--yes` 略過。輸出用英文，和其他腳本一致。摘要格式：

  ```
  Summary
    import    12 challenges (10 new, 2 updated)
    publish   11 published, 1 up to date, 0 failed
    cleanup   done
    CTFd      http://192.168.56.20:8000
    result    OK
  ```

- Alpine 上 AppArmor 尚未生效時，`release.sh` 拒絕執行並提示重開機，避免封裝出少一層保護的 VM。

#### 清理

Desktop 版的清理不變。伺服器版的完整清理分兩段，`--dry-run` 與 `--instances-only` 只影響第一段或完全不做。

第一段在 api 容器裡，沿用 `run_cleanup`，保留規則依版本調整：

- 不保留範本的基底 image，也不套用 `CLEANUP_KEEP_IMAGES`（golang 等），因為封裝後不再 build。
- 題目用的 image 刪除本機副本，只留 registry 裡那一份。registry 裡 CTFd 題目用到的 tag、mirror 與 scenario 照舊保留。

第二段在主機上，由 `cleanup.sh` 在第一段成功後執行，稱為封裝：

1. 停止並移除 `api`、`app-db` 與 `ctfd-setup` 的容器、image，以及 `app-db`、`app-data` 兩個 volume，再清一次沒有容器使用的 image。
2. 清空容器 log、`/var/log` 下的 log、`/tmp`、root 的 shell 歷史。
3. 清套件快取（Alpine 是 `/var/cache/apk`，Ubuntu 是 `apt-get clean`），移除安裝程式加裝、執行時用不到的套件（Alpine 的 curl）。
4. 把根檔案系統的空白空間與 swap 填零。swap 分割區保留開頭的 1 MiB（標頭、UUID 與標籤都在裡面），只把後面填零，不重建，因為 busybox 的 `mkswap` 不能指定 UUID。`--no-zero` 可跳過。文件要提醒這一步會讓主機上的虛擬磁碟檔暫時長大。
5. 寫入 `/etc/challsmith/sealed`。

封裝後，`install.sh` 與 `release.sh` 看到這個標記就拒絕執行並說明：封裝後的 VM 只用來匯出，要改題目請回到快照。原因是資料庫已不在，再發佈會在 CTFd 產生重複的題目。確認訊息要清楚列出封裝會移除什麼，文件建議執行 `release.sh` 之前先拍快照。

Ubuntu `--server` 的封裝做同樣的事，swap 是檔案時改處理該檔案。

#### 解除安裝

`uninstall.sh` 依版本移除對應的服務與防火牆表，Alpine 上移除 OpenRC 服務。GRUB 的 `lsm=` 參數與 apparmor 套件保留並列在「保留的項目」裡。

封裝標記放在 `/etc/challsmith`，解除安裝會刪掉它，而 volume 預設保留，重裝後再發佈就會在 CTFd 產生重複的題目。所以已封裝的 VM 解除安裝時必須加 `--volumes`，沒加就拒絕並說明原因。

#### 測試

- 後端：`app.cli.release` 的單元測試（來源覆蓋、不合法題目、失敗不清理、摘要與結束碼、token 不落地），伺服器版保留規則的測試，匯入上限的測試。
- 新增 `tests/server-isolation.sh`（sh），在伺服器版 VM 上檢查 instance 連不到外網、DNS、VM 本身與平台容器，連得到 192.168 的其他主機，並回報 AppArmor 是否生效。每個「連不到」都要有對照組，略過的項目要列出來，不能印成通過。
- 從外部的檢查用 Ubuntu VM 扮演 Kali：連得到 CTFd 與題目 port，連不到 3000、5000 與容器位址，接得到 instance 的 reverse shell。
- 驗收：Alpine VM 從快照的乾淨狀態安裝、重開機、`release.sh` 匯入並發佈、封裝、再重開機，然後從 Ubuntu VM 註冊、啟動題目、解題。另外量封裝前後的磁碟用量。Ubuntu VM 上 Desktop 版就地升級加 e2e，確認沒有被影響。
- 題目 image 只留 registry 一份之後，要實測每一種範本的題目都能從 registry 取出並啟動。
- 封裝不可逆，所以破壞性的測試都從快照開始。我只有 SSH，快照由使用者還原，每一輪測試前我會先提出。
- Ubuntu `--server` 也要實機驗收安裝與封裝。唯一的 Ubuntu VM 同時是 Desktop 版迴歸測試的對象，也是扮演 Kali 的那一台，所以這一輪排在最後，測完由使用者還原快照。使用者在 12 月 15 日替它拍了快照，當時裝的是 main（365b0bf）、資料庫是 MariaDB 11.8，也就是第一個 PR 就地安裝之前的狀態。

#### 文件

英文與繁體中文同步更新：`install.md`（兩種版本、Alpine 的需求與步驟、`--server`、AppArmor 與重開機）、`release.md`（`release.sh`、伺服器版的清理與封裝、匯出 OVA 的步驟與快照建議）、`security.md`（伺服器版的信任模型、對外的 port、伺服器防火牆、AppArmor）、`development.md`（新的測試）、`troubleshooting.md`（Alpine 上 Docker 起不來、主控台的網址不對）、兩份 README 與 `challsmith.env.example`。

## 不做的事

- 不在伺服器版提供任何出題或修改題目的介面。
- 封裝後的 VM 不支援再次匯入或發佈。
- 不支援 Ubuntu 與 Alpine 以外的系統，也不支援 Alpine 上的 Desktop 版。
- 不處理審查報告的其他項目，除了上面明講一起做的第 2 項與第 5 項。
- SSH host key 與 machine-id 的重新產生不在這次範圍（匯出的每一份 OVA 會共用 host key），文件會註明。

## 尚未驗證

- 本機沒有 image 時，scenario 能否從 `localhost:5000` 取出題目 image 並在等候時間內啟動。
- `COMPOSE_PROFILES` 寫在 `--env-file` 的檔案裡是否生效。
- CTFd 的 image 裡用 `python3` 加 requests 呼叫 chall-manager 是否可行。
- OpenRC 的 `rc_need` 是否達到「防火牆失敗 Docker 就不啟動」，以及重新啟動 docker 是否帶動開機重設服務。
- GRUB 以外的開機方式（extlinux）只有警告，沒有實測。
- 經由會重新簽發 TLS 憑證的 proxy 安裝 Alpine 的情況。開發用的兩台 VM 都直接連外，沒有這種環境可以實測。

## 留給實作者

函式庫裡函式的切法與命名、OpenRC 服務檔的細節、伺服器防火牆規則的確切寫法（以上面三點要求與測試為準）、`app.cli.release` 內部如何取得批次進度、摘要的對齊方式。
