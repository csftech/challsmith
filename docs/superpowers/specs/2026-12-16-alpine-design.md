# Alpine 支援的設計

- 日期：2026-12-16
- 狀態：等待確認

## 目的

challsmith 有兩條路線。Ubuntu Desktop 是出題機，裝 web 介面（:3000）讓出題者出題，也裝 CTFd 讓出題者測試，題目以 Git 或本機備份保存。Alpine 是交付給學員的成品，只當 CTFd 平台，匯出成 OVA 交出去，學員匯入、開機之後，從外部的 Kali VM 連進來解題。

這份文件說明怎麼讓同一套安裝程式支援 Alpine，同時維持 Ubuntu Desktop 的現況。

## 目標

- `install.sh` 自動判斷是 Ubuntu Desktop 還是 Alpine，安裝對應的內容。
- Alpine 以 root 安裝，不建立 aps 與 ops，不裝 web 介面、Burp Suite 與 Firefox 設定。
- 兩種系統都裝 open-vm-tools 與 git。
- Alpine 啟用 AppArmor，讓 Docker 以預設的 profile 限制每個 container，和 Ubuntu 相同。
- Alpine 上用一支腳本從 Git 或本機備份匯入題目、全部發佈、執行清理，最後印出簡短的摘要。
- 收尾時刪除原本的安裝資料夾，打開禁止連外的防火牆，用 zerofree 清掉磁碟上已刪除檔案留下的內容，然後關機，接著匯出 OVA。
- 學員開機後，在登入提示上方就看得到 CTFd 的網址。
- 學員的 Kali 連得到 CTFd 與題目的 instance，instance 可以 reverse shell 回 192.168.0.0/16。交付之後，VM 本身與它的 container 都不能連到網際網路。

## 不做的事

- Ubuntu Desktop 不增加新功能。維持現狀指的是使用者看得到的結果：安裝的檔案、服務、帳號與防火牆相同，就地更新之後原本的密碼與資料照常使用。產生密碼的方式與腳本內部的寫法可以改變。
- 除了 AppArmor，不另外開其他安全模組。Yama 與 Landlock 已經預設啟用，SELinux 這類模組沒有編進 Alpine 的核心。lockdown 防的是修改執行中的核心，但學員擁有整台 VM，從主控台就能取得 root，所以對這個用途沒有幫助。
- swap 與其他可能殘留的機敏資訊先不處理，驗收時檢查整台 VM，結果再討論（見「驗收」）。

## 做法

考慮過三種：

1. 入口分流：Ubuntu 保留現在的 bash 腳本，Alpine 另寫一份 sh 腳本。兩份要各自維護，不採用。
2. 改寫成一支 sh 腳本，共用的步驟抽出來，兩種系統不同的步驟集中在各自的檔案。採用，這是使用者的選擇。
3. 在 Alpine 裝 bash 沿用現在的腳本：腳本裡的 apt、systemd 與 aps 帳號仍然要依系統分開，並沒有比較省事，不採用。

## 設計

### 1. 腳本的結構

- `install.sh`、`uninstall.sh`、`cleanup.sh` 與新的 `release.sh`、`finalize.sh` 都是 POSIX sh（`#!/bin/sh`），在 Ubuntu 的 dash 與 Alpine 的 busybox ash 都能執行。
- `infra/install/lib.sh` 放兩種系統共用的步驟：讀 `challsmith.env`、產生密碼、複製程式到 `/opt/challsmith`、Nexus 帳密、啟動 compose、確認 CTFd 與 registry、套用 mana、安裝 Pulumi plugin、build 並推 scenario。
- `infra/install/ubuntu.sh` 與 `infra/install/alpine.sh` 只放兩邊不同的步驟，兩個檔案提供同一組函式，例如套件、Docker 的 proxy 設定與服務、防火牆與開機服務的安裝和移除、帳號、結尾的訊息。`install.sh` 讀 `/etc/os-release` 決定載入哪一個。
- `ID=ubuntu` 而且有任何一個 `ubuntu-desktop` 開頭的套件已安裝，是 Ubuntu Desktop。`/etc/os-release` 分不出 Desktop 與 Server，這類套件是 Ubuntu Desktop 才有的。不檢查版本。`ID=alpine` 是 Alpine。其他系統拒絕安裝，Ubuntu Server 也一樣，因為出題要用桌面上的 Firefox 與 Burp Suite。Docker Engine 27 以上的檢查保留。

### 2. 兩種系統的差異

| 項目 | Ubuntu Desktop | Alpine |
|---|---|---|
| 執行 compose 的帳號 | aps | root |
| 建立帳號 | aps 與 ops | 不建立 |
| 加裝的套件 | 現在的清單，加上 open-vm-tools 與 git | docker、docker-cli-compose、docker-cli-buildx、nftables、apparmor、python3、curl、git、zerofree、open-vm-tools |
| AppArmor | 系統預設已啟用 | 安裝程式最後一步設定，重新開機後生效 |
| 服務 | systemd | OpenRC |
| web 介面（:3000） | 有 | 沒有 |
| CTFd 的 port | 127.0.0.1:8000 | 0.0.0.0:8000 |
| ops 防火牆 | 有 | 沒有 |
| instance 防火牆 | 有 | 有，同一份規則 |
| 禁止連外的防火牆 | 沒有 | 收尾時打開 |
| 登入提示上的 CTFd 網址 | 沒有 | 每次開機更新 |
| Burp Suite 與 Firefox 設定 | 有 | 沒有 |

python3 與 curl 是共用的安裝步驟要用的工具。主機上的 git 用來取得與更新 challsmith 的程式，`release.sh` 從 Git 匯入題目時用的是 api container 裡的 git。`rsync`、`envsubst` 與 `openssl` 只用在很小的地方，改用兩邊都內建的 tar、awk 與 `/dev/urandom`：複製程式時用 tar 排除不該複製的檔案，`backend` 與 `frontend` 先刪除再複製，讓它們和來源完全一致。

web 介面在 compose 裡放進一個 profile，只有 Ubuntu Desktop 啟動它。CTFd 綁定的位址由安裝程式寫進設定，compose 從設定讀取。

### 3. Alpine 上的流程

```
apk add git && git clone <challsmith 的網址>   # 第一次取得程式時
./install.sh                          # 在原本的安裝資料夾執行一次：CTFd、chall-manager、api，不裝 web，最後設定 AppArmor
reboot                                # 載入 AppArmor
cd /opt/challsmith
./release.sh --git <網址> [--branch <branch>] [--dir <目錄>]
./release.sh <備份.tar.gz>             # 匯入、全部發佈、清理、印出摘要
（這時可以先用 Kali 看過 CTFd）
./finalize.sh                         # 收尾，完成後關機
```

關機之後在 VMware 匯出 OVA。安裝與發佈時 VM 可以直接連外，也可以經由 `challsmith.env` 的 proxy 與 Nexus 設定，和 Ubuntu Desktop 相同。

### 4. AppArmor

Alpine 的核心已經編進 AppArmor，只是沒有在預設啟用的清單裡。安裝程式的最後一步加裝 `apparmor` 套件，讓它的服務開機時載入，並在 GRUB 的核心參數 `lsm=` 加上 apparmor（保留核心原本啟用的模組），再重新產生 GRUB 的設定。`install.sh` 只執行一次，結束時提醒重新開機，重新開機之後 AppArmor 才生效。

Docker 每次啟動 container 時才決定要套用哪個 AppArmor profile，沒有指定 profile 的 container 在 AppArmor 啟用之後啟動，就會套用 Docker 預設的 `docker-default`。所以安裝時建立的 container，重新開機之後也受 AppArmor 限制，之後 chall-manager 建立的 instance 也一樣。

只支援 GRUB，也就是 Alpine 以 UEFI 安裝時的預設。用其他開機程式時，安裝程式說明要手動加上的核心參數，並以非 0 的結束碼結束，其他安裝步驟這時都已經完成。

### 5. release.sh

`release.sh` 和現在的 `cleanup.sh` 一樣，在 api container 裡執行後端的程式（新增 `python -m app.cli.release`），用的是 web 介面背後同一套匯入、發佈與清理，不需要在主機上用 curl 或 jq 呼叫 HTTP API。

- 來源是 Git 時，私有 repo 的帳號與 token 由環境變數提供，只在這次執行時使用，不存進資料庫。備份檔經由 stdin 送進 container。
- 匯入以來源為準，讓 CTFd 的題目和這次的來源一致：資料庫裡有、來源沒有的題目，在發佈之前從資料庫與 CTFd 刪除，同一題在兩邊的內容不同時，一律採用來源的版本。來源裡有不合格的題目時，在匯入之前就停下來並列出原因，資料庫與 CTFd 都不會有任何改變。
- 全部發佈成功才執行清理，也就是 web 介面上的「發佈前清理」。有題目發佈失敗時不清理，build 用的 image 留著，修正之後可以直接重跑。
- 最後印出摘要，例如：

```
Summary
  source     git https://github.com/example/challenges (main, challenges)
  imported   12 challenges
  removed    1 challenge
  published  12 of 12
  cleanup    done
  CTFd       http://<VM-IP>:8000
  result     OK
```

失敗時 `result` 是 `FAILED`，摘要上方列出失敗的題目與一行原因，結束碼不是 0。

### 6. finalize.sh

只在 Alpine 上執行，要先輸入確認字，接著依序：

1. 再執行一次清理。發佈之後如果用 Kali 測試過，測試帳號與 instance 會被清掉。
2. 清掉安裝程式寫下的 proxy 與 Nexus 設定，也就是 `/opt/challsmith/challsmith.env` 裡的值與 Docker 的 proxy 設定，再重新建立 api container，讓它的環境變數不再帶這些值。`/etc/apk/repositories` 裡指向 `NEXUS_APK_URL` 的來源改回 Alpine 官方的 CDN。setup-alpine 回答 proxy 時寫下的 `/etc/profile.d/proxy.sh` 也一併刪除，它含 proxy 的帳密。
3. 刪除原本的安裝資料夾，路徑由 `install.sh` 記下，也刪除 root 的 shell history，避免在 console 打過的 token 跟著 VM 出去。
4. 打開禁止連外的防火牆。
5. 停止 Docker 與其他服務，把根目錄的檔案系統改成唯讀，執行 zerofree，然後關機。

zerofree 只能處理 ext2、ext3 與 ext4，Alpine 預設的根目錄是 ext4（使用 LVM 時也是），根目錄不是這幾種時，finalize 在做任何事之前就拒絕。AppArmor 沒有啟用時也一樣拒絕，交付的 VM 一定有 AppArmor。

每一步重跑都不會出錯，所以中途失敗時修正原因再執行一次即可。根目錄改不成唯讀時，說明原因並停止，重新開機就會恢復服務。

### 7. 防火牆

- instance 防火牆沿用現在的規則檔，兩種系統相同。同一個 instance 裡的 container 照常互連，例如 php 連 db。不同的 instance 之間不能互連，不論是不同的題目，還是同一題的另一個 instance。instance 也連不到 CTFd、chall-manager、registry 與 api，對外只能連到 192.168.0.0/16。Alpine 另外載入一個規則檔，instance 連不到 VM 本身的任何服務，不論 DHCP 給 VM 的是哪個位址，經由 VM 的位址連回自己對外的 port 也一樣，同一個 instance 裡的 container 用服務名稱互連。Ubuntu Desktop 維持現狀，出題者可以用 ops 帳號在 VM 上開 listener，測試 reverse shell。平台的服務之間照常互連，例如 CTFd 要呼叫 chall-manager。Alpine 用一個 OpenRC 服務在 Docker 之前載入它，Docker 要等這個服務啟動之後才會啟動，和 Ubuntu 的 systemd 單元相同。
- 禁止連外的規則是新的檔案，只在 Alpine 收尾時放進去，之後每次開機由同一個服務載入。VM 本身與平台的 container 只能連到 loopback、192.168.0.0/16，以及平台服務之間在 Docker 網路裡的連線，回應與 DHCP 照常通過，其他目的地一律丟棄，IPv6 也一樣。instance 仍然受上面的 instance 防火牆限制，不會因為這條規則多連到任何地方。
- 連進來的連線不限制，因為 Kali 要連 CTFd（8000）與 instance 的 port。SSH 維持系統原本的設定。

### 8. 開機

Alpine 的開機服務做三件事：偵測 VM 的位址（沿用 `host-ip.sh`）、把 CTFd 的網址寫進 `/etc/issue`（登入提示上方的訊息）、在背景刪除開機前留下的 instance（沿用 `reset-instances.sh`）。Docker 重新啟動時也會再執行一次，和 Ubuntu Desktop 相同，沒有偵測到位址時，訊息會說明這台 VM 沒有網路位址。

開機重設是經由 api container 刪除 instance，所以 api 與出題資料庫會留在交付的 VM 裡，只是沒有 web 介面。

### 9. 文件

`docs/en` 與 `docs/zh-TW` 同步更新：install（新增 Alpine 一節）、release（Alpine 的發佈、收尾與匯出 OVA）、security（禁止連外，以及收尾清掉了什麼）、README。

## 驗收

- Ubuntu Desktop：在現在的安裝上就地更新，安裝的檔案、服務、帳號與防火牆和更新前相同，e2e 與 ops 隔離檢查通過。
- Alpine：在乾淨的 VM 上安裝兩次，一次直接連外，一次經由測試用的 proxy，分別用 Git 與備份發佈，執行收尾，重新開機後確認登入提示有 CTFd 的網址，AppArmor 已啟用，instance 的 container 套用了 Docker 預設的 profile。以另一台 VM 代替 Kali，確認連得到 CTFd、能啟動 instance、能送出 flag、instance 能 reverse shell 回來。也確認同一題的 container 之間連得到（例如 php 連 db），而從 instance 裡連不到其他 instance、CTFd、chall-manager、registry 與 VM 本身的服務，並確認 VM 本身、CTFd 與 instance 都連不到網際網路。
- 機敏資訊：測試時在 proxy 帳密、`nexus.credentials` 與 Git token 放可以辨認的假值，收尾之後搜尋整顆磁碟（包括 swap 與沒有使用的區塊）與 Docker 的資料，把找到的地方列出來，和使用者討論要不要處理。

## 設計時做的決定

1. api 與出題資料庫留在交付的 VM，因為開機重設要用 api。題目的原始檔也留著：flag 本來就在 CTFd 的資料庫、題目程式本來就在 instance 的 image 裡，拿到 OVA 的人可以取得 root，刪掉出題資料庫幫助不大；flag 也有每個 instance 不同的動態後綴，被拿走也還可以接受。
2. Alpine 加裝 python3 與 curl 給共用的安裝步驟使用，安裝之後保留。
3. `release.sh` 與 `finalize.sh` 分開，在不可逆的收尾之前，可以先用 Kali 確認 CTFd。
4. 來源有不合格的題目時不發佈，有題目發佈失敗時不清理。
5. 禁止連外之後，VM 與平台的 container 還能連的是 loopback、192.168.0.0/16，以及平台服務之間的連線。
6. Alpine 的 AppArmor 在安裝的最後一步設定，重新開機後生效，只支援 GRUB 開機。
7. `release.sh` 讓 CTFd 和這次的來源一致，來源沒有的題目會從資料庫與 CTFd 刪除，交出去的 CTFd 不會留著舊的或測試用的題目。
8. Alpine 上的 instance 連不到 VM 本身的任何服務：多載入一個規則檔，它的 input chain 只放行 instance 收到的回應。送到 VM 自己的封包一定經過 input，所以不需要知道 DHCP 給 VM 的位址；經由 VM 的位址連到對外 port 的連線會被 Docker 改寫目的地、改走 forward，由同一個檔案的 forward chain 拒絕。連到 Kali 的 reverse shell 走 forward 而且沒有被改寫，不受影響。Ubuntu Desktop 不載入這個檔案，出題者仍可讓 reverse shell 連回 VM 測題目。

## 留給實作的事

- busybox 與 GNU 工具的選項差異（例如 `ip`、`tar`），以實機為準。
- OpenRC 服務的寫法，以及讓 Docker 等防火牆服務先啟動的設定方式。
- `release.sh` 的參數細節與摘要的確切格式。
