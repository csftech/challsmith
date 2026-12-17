[English](../en/release.md) | 繁體中文

# 交付 VM

這一頁寫給負責交付 VM 的人，說明匯出 VM 給新人之前，清理會刪除與保留哪些東西，以及在 Alpine 上如何用 `release.sh` 發佈題目、用 `finalize.sh` 收尾，再匯出成 OVA。

## 執行清理

要把 VM 匯出給新人之前，請開啟 web app 的清理頁面並輸入 `CLEANUP`，或以 `aps`（或 root）執行 `sudo ./cleanup.sh`，它會要求相同的確認。在 Alpine 上，`release.sh` 與 `finalize.sh` 會替你執行清理（見[在 Alpine 上發佈](#在-alpine-上發佈)）。

`sudo ./cleanup.sh --dry-run` 會印出要移除與保留的項目清單，不做任何變更。確認之前，清理頁面也會列出同樣的清單。

有題目正在發佈，或批次發佈還在進行時（即使正在兩題之間），清理與重建 scenario 都會被拒絕。請等它結束，或在題目列表按「取消剩下的題目」。

## 會刪除的項目

- 所有 chall-manager 的 instance，以及殘留的 `challenge-*` container、網路與 volume。
- 所有不是管理者的 CTFd 使用者。
- 所有 web app 的 session，所以你也會被登出。
- 沒有任何東西需要的 Docker image 與本機 registry tag，接著清掉 build cache、build 紀錄（BuildKit 會保留最近幾次 build 及完整的輸出）與沒在用的匿名 volume，具名 volume 會保留。之後會對 registry 做 garbage collection，空間才會真的釋放，執行期間 registry 會短暫停止。
- Nexus 帳密 `/etc/challsmith/secrets/nexus.credentials`。

題目、git 設定與 CTFd 管理者帳號都會保留。

## 一律保留的 image

下列 image 與 registry tag 一律保留：

- 任何 container 使用中的 image，不論 container 是否在執行，所以 challsmith 的服務都包含在內。
- CTFd 題目會執行的 image，從每個 `dynamic_iac` 題目的 `additional` 讀取，單一 container 看 `image`，多 container 看 `services[].image`。
- registry 裡的 scenario，也就是 `challsmith/scenarios/*`。
- 範本的基底 image，包括 `backend/templates/**/Dockerfile` 裡每個 `FROM`，以及 `template.yml` 裡只指定 image 的服務（例如 `mariadb:lts`），本機與 registry 裡的 mirror 副本都算。
- `challsmith.env` 的 `CLEANUP_KEEP_IMAGES` 列出的 image。格式是以逗號分隔、比對 `repo:tag` 的萬用字元，預設為 `csftech/php-ext:*,golang:1.27-alpine`，安裝與重新建置時要用 golang 建置 scenario。

registry tag 是依 manifest digest 刪除的，所以如果有保留的 tag 指向同一個 digest，這個 tag 也會留下。

其他的都會移除，例如舊的 build、e2e 的 image、手動 pull 的 image，需要時可以透過 Docker Hub mirror 或下次發佈取回。instance 關閉之後會重新計算一次清單，只有那些 instance 用到的 image 也會一併移除。

## 在 Alpine 上發佈

Alpine 沒有 web app，安裝並重新開機之後，由 `release.sh` 發佈題目，再由 `finalize.sh` 為交付收尾，兩者都以 root 在 `/opt/challsmith` 執行。

### 用 release.sh 發佈

```
cd /opt/challsmith
./release.sh --git <URL> [--branch <branch>] [--dir <folder>]
./release.sh <backup.tar.gz>
```

來源可以是 Git repo，也可以是從 web app 下載的備份檔（見 [git 與備份](sync.md)），備份檔的路徑以執行 `release.sh` 時所在的資料夾為準。`--branch` 預設是 `main`，`--dir` 是題目在 repo 裡的資料夾，預設是 `challenges`。網址裡不能放帳密，私有 repo 要先用 `export` 設定 `CHALLSMITH_GIT_USER` 與 `CHALLSMITH_GIT_TOKEN`，它們只在這次執行時使用，不會存進資料庫。

`release.sh` 以來源為準，讓資料庫與 CTFd 和來源一致：

- 發佈之前，資料庫裡有、來源沒有的題目會從資料庫與 CTFd 刪除，每刪一題印一行 `Removing <slug>: not in the source.`。所以 `--branch` 或 `--dir` 打錯時會刪掉題目，改用正確的來源重跑，題目就會回來。
- 同一題在兩邊不同時，採用來源的版本。
- 來源有不合格的題目時什麼都不改，只列出這些題目與原因。來源一題都沒有時是錯誤。

接著 `release.sh` 會依序 build 並發佈每個題目，可能要花一段時間，全部發佈成功才會執行發佈前清理（見[會刪除的項目](#會刪除的項目)）。有題目發佈失敗時不清理，已經 build 好的 image 會留著，在來源修正那一題之後重跑 `release.sh` 即可。全部發佈成功、執行過清理之後，存放的 Nexus 帳密已經刪除，之後若還要搭配需要登入的 Nexus 重跑 `release.sh`，請先把 `nexus.credentials` 放回 `challsmith.env` 旁邊，再執行一次 `./install.sh`（見 [Nexus 套件來源](install.md#nexus-套件來源)）。

`release.sh` 只在 Alpine 執行，在 Ubuntu Desktop 上請用 web app 發佈。

按 Ctrl-C 或 SSH 斷線（HUP）都會中斷這次發佈，重跑 `release.sh` 就能接著完成。發佈時間很長時，請用 `nohup` 執行，SSH 斷線也不會中斷，例如 `nohup ./release.sh <backup.tar.gz> > /tmp/release.log 2>&1 &`，再用 `tail -f /tmp/release.log` 看進度。

### 摘要

`release.sh` 最後會印出摘要，例如：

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

| 欄位 | 意思 |
|---|---|
| `source` | Git repo 與它的 branch、資料夾，或是 `backup archive`（備份檔） |
| `imported` | 寫進資料庫的來源題目數，內容沒有變的題目也算在內。來源有不合格的題目時是 `nothing` |
| `removed` | 因為來源沒有而刪除的題目數。刪除失敗時是 `failed`，發佈會在這裡停下 |
| `published` | `<n> of <全部>`，也就是在 CTFd 上的題目數，已經發佈而且沒有改變的題目也算在內。前面的步驟停下時是 `skipped`，整個發佈停下時是 `failed` |
| `cleanup` | 完成時是 `done`，沒有全部發佈成功時是 `skipped`，清理失敗時是 `failed` |
| `CTFd` | 學員連線用的 CTFd 網址 |
| `result` | 全部發佈並清理完成時是 `OK`，否則是 `FAILED` |

摘要上方會列出不合格與沒有發佈成功的題目，各附一行原因，每個發佈失敗的題目也會印出發佈 log 的最後 20 行。結束碼在 `OK` 時是 0，`FAILED` 時是 1，參數錯誤時是 2，按 Ctrl-C 中斷時是 130。匯入本身失敗時，例如連不上 Git，`release.sh` 不印摘要，只印出 `release failed:` 與原因，並以 1 結束。

### 用 finalize.sh 收尾

`finalize.sh` 無法復原，所以請先從 Kali VM 確認 CTFd，例如啟動一個 instance 並送出 flag，再於 `/opt/challsmith` 執行：

```
./finalize.sh
```

它會先檢查四件事，任何一項不通過就什麼都不改：AppArmor 已經啟用（見[重新開機後 AppArmor 沒有啟用](troubleshooting.md#重新開機後-apparmor-沒有啟用)），根目錄的檔案系統是 ext2、ext3 或 ext4，系統裝有 zerofree，以及 `install.sh` 記下的資料夾是 challsmith 的程式資料夾（已經不存在也可以）。檢查通過後，它會列出下列五個步驟，輸入 `finalize` 才會執行，加上 `--yes` 則不詢問：

1. 再執行一次發佈前清理，用 Kali 測試時建立的帳號與 instance 也會清掉。
2. 清掉 proxy 與 Nexus 的設定，包括 `/opt/challsmith/challsmith.env` 裡的值、`/etc/conf.d/docker` 裡 Docker 的 proxy 設定、api 讀取的 `/etc/challsmith/secrets` 裡三個 `upstream_*` proxy 檔案，以及 api container 環境變數裡的 Nexus 設定，api container 會重新建立。`/etc/apk/repositories` 裡以 `NEXUS_APK_URL` 開頭的來源，改回 Alpine 官方的 CDN。如果在 `setup-alpine` 回答了 proxy 的問題，它寫下的 `/etc/profile.d/proxy.sh` 也會刪除。
3. 刪除執行 `install.sh` 的資料夾，以及 root 的 shell history（`/root/.ash_history`）。
4. 打開禁止連外的防火牆（見[禁止連外的防火牆](security.md#禁止連外的防火牆)）。
5. 停止 Docker 與其他服務，把根目錄改成唯讀，用 zerofree 把沒有使用的區塊寫成零，然後關機。

每一步重跑都不會出錯，某一步失敗時，`finalize.sh` 會說明是哪一步，修正原因之後再執行一次即可。第 5 步失敗時服務已經停了，重新開機就會恢復（見[根目錄改不成唯讀](troubleshooting.md#根目錄改不成唯讀)）。

### 匯出 OVA

VM 關機之後，在 VMware Workstation 把它匯出成 OVA（File > Export to OVF，存成 `.ova`）。學員匯入 OVA 並開機之後，從自己的 Kali VM 開啟登入提示上顯示的 CTFd 網址，VM 沒有網路位址時，登入提示會改為說明這件事。

## 相關行為

- 在 web app 刪除題目時，也會一併移除它 build 出來的 image，本機與 registry 都會刪。這時不做 garbage collection，空間要等下次清理才會釋放。
- 匯出之前，也請閱讀[安全性](security.md)，了解匯出的 VM 保護了什麼、沒有保護什麼。
