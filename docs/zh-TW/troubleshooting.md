[English](../en/troubleshooting.md) | 繁體中文

# 疑難排解

這一頁寫給遇到問題的維護者與出題者，說明如何找出 instance 啟動失敗背後的真正錯誤，以及已知且刻意保留的限制。

## 建立 instance 失敗

建立 instance 失敗時，CTFd 只會顯示「Scenario does not match specification.」，真正的錯誤訊息在 chall-manager：

```
cd /opt/challsmith
docker compose -p challsmith logs chall-manager
docker compose -p challsmith exec chall-manager ls /var/lib/pulumi/logs
```

Pulumi 的 log 放在 `cm-pulumi` volume，也就是 chall-manager 內的 `/var/lib/pulumi`。常見原因有 `additional` 的鍵填錯（scenario 會指出是哪一個）、image 沒有推到 `localhost:5000`，以及沒有安裝 Pulumi docker plugin。

## 連結出現了，服務卻還沒準備好

即使 container 還不是 healthy，instance 的連結照樣會給，所以新人打開時，服務可能還在啟動。請檢查：

- 該服務的 `HEALTHCHECK`，包括 image 有沒有設定與 `--start-period`（見[等候 container healthy](authoring.md#等候-container-healthy)）。
- 設定頁的等候上限。達到上限就不再等，0 代表不等候。
- Docker 自己的 container health 記錄：

```
docker ps --filter name=challenge-
docker inspect -f '{{json .State.Health}}' <container>
```

第一個指令用來找出 container，第二個會顯示它的健康狀態與最近幾次檢查的輸出。

## 重新整理後才出現連結

按下 Launch the challenge 後，按鈕先顯示 Waiting...，接著變成 Launch an instance 卻沒有連結，瀏覽器 Console 出現 `TypeError: NetworkError when attempting to fetch resource.`。等 instance 建好後重新整理，連結才會出現。

原因在 VM 上的 Firefox。啟動 instance 時，Docker 會在 VM 上建立網路，Firefox 把這當成網路變動，接著關掉之後 5 秒內沒有收到資料的請求。啟動請求在 instance 建好之前不會收到任何資料，所以只要網路建立後還要再等超過 5 秒，請求就會被切斷，例如 VM 比較慢，或連結要等 container healthy 才給。instance 本身照樣會建好。

`sudo ./install.sh` 會用 Firefox 政策關掉這項偵測，也就是在 `/etc/firefox/policies/policies.json` 把 `network.notify.changed` 設為 false。執行後請重新啟動 Firefox，政策生效時 `about:policies` 會列出它。Chromium 不受影響。

## Docker 起不來

instance 防火牆的規則表沒有載入時，Docker 不會啟動。請檢查：

```
systemctl status challsmith-instance-firewall
sudo nft list table inet challsmith_instances
```

重新執行 `sudo ./install.sh` 可以再安裝服務與規則。

Docker 只在啟動時檢查規則表，在它執行期間，`nft flush ruleset`、`nft delete table inet challsmith_instances`，或是用 Ubuntu 預設的 `/etc/nftables.conf`（開頭就是 `flush ruleset`）啟動或重新啟動 `nftables.service`，都會刪掉規則表，執行中的 instance 就不再受限制。清空整個規則集也會刪掉 Docker 自己的規則與 `ops` 防火牆，所以請不要以預設設定啟用或啟動 `nftables.service`。要恢復規則，請執行下面的指令，再用 `sudo tests/ops-isolation.sh` 確認結果：

- 只有 challsmith 的規則表（`inet challsmith_instances`、`inet challsmith_ops`）不見時，執行 `sudo systemctl restart challsmith-instance-firewall challsmith-ops-firewall`。規則表不見的期間，instance 或 `ops` 開的連線，在規則表重新載入時會被切斷。
- 清空整個規則集或啟動過 `nftables.service` 之後，先執行上面的指令，再執行 `sudo systemctl restart docker`，這會重設執行中的 instance。

Alpine 上由 OpenRC 服務 `challsmith-firewall` 載入規則，這個服務沒有啟動時，Docker 也不會啟動，可以用 `rc-service challsmith-firewall status` 檢查。清空整個規則集或啟動過 Alpine 的 `nftables` 服務之後，先執行 `rc-service challsmith-firewall reload` 重新載入 instance 防火牆（執行過 `finalize.sh` 的 VM 也會一併載入禁止連外的防火牆），再執行 `rc-service docker restart`，這會重設執行中的 instance。

題目需要外網是設計上不支援的情況（見[題目 instance 的防火牆](security.md#題目-instance-的防火牆)）。

## 重新開機後 AppArmor 沒有啟用

在 Alpine 上，AppArmor 啟用之後，`cat /sys/module/apparmor/parameters/enabled` 會印出 `Y`。沒有啟用時：

- 安裝結尾印出 `AppArmor is not turned on: fix the error above first.`，代表最後一步失敗了，上面的訊息會說明原因與要怎麼處理。排除原因後再執行一次 `./install.sh`，然後重新開機。
- 安裝沒有報錯時，先用 `cat /proc/cmdline` 確認核心有沒有拿到參數，`lsm=` 裡應該要有 `apparmor`。沒有的話，再執行一次 `./install.sh` 後重新開機，AppArmor 還沒啟用時，`install.sh` 每次都會重新產生 GRUB 的設定。

## VM 不是以 GRUB 開機

Alpine 上的安裝程式只能經由 GRUB 啟用 AppArmor，而 Alpine 要裝在韌體為 UEFI 的 VM 上才會使用 GRUB。用其他開機程式時，最後一步會印出 `This system does not boot with GRUB` 與要加上的 `lsm=` 參數，安裝在完成其他步驟之後以非 0 的結束碼結束，這時請把這個參數加進該開機程式的核心參數再重新開機，或是在韌體設成 UEFI 的 VM 上重新安裝 Alpine。

## 根目錄改不成唯讀

`finalize.sh` 的第 5 步會停止服務，把根目錄改成唯讀，再交給 zerofree。如果還有行程在寫入根目錄，就改不成唯讀，`finalize.sh` 會以 `Step 5 failed: the root file system cannot be made read-only` 停下。這時服務已經停了，重新開機就會恢復，接著不要先做其他事，直接再執行一次 `./finalize.sh`。還是失敗的話，先停掉會寫入磁碟的服務再執行，`rc-status` 會列出執行中的服務。

## 已知限制

1. instance 不會在 VM 重開機或 Docker 重新啟動後保留，這是刻意的設計。Docker 可能替重新啟動的 container 分配新的對外 port，CTFd 就會顯示失效的連線網址。
   - 因此 instance 的 container 以重啟策略 `no` 建立。
   - 開機以及每次 Docker 啟動時，由 `challsmith-boot-reset.service`（`install.sh` 會安裝並啟用，腳本是 `infra/boot/reset-instances.sh`）最多等五分鐘，等 api 與 chall-manager 就緒後執行 `cleanup.sh --instances-only --yes`。
   - 所有 chall-manager instance 與殘留的 `challenge-*` container、network 和 volume 都會被刪除，CTFd 使用者與 web 登入狀態則保留。
   - 新人事後重新開一個 instance 即可，flag 也會跟著改變。
   - 剛開機時請先等重設完成（用 `systemctl status challsmith-boot-reset` 確認）再開 instance，因為重設期間開的 instance 可能被刪掉。
   - 這個 unit 失敗時會記錄在 journal（`journalctl -u challsmith-boot-reset`），不會影響其他服務。
   - Alpine 上由 OpenRC 服務 `challsmith-boot` 在背景執行同樣的重設，log 在 `/var/log/challsmith-boot-reset.log`。
2. php 單一 container 的題目使用 `php -S`，它是單執行緒，一台 VM 只有一位新人使用時沒有問題。
3. 拿到 vmdk 或 OVA 的人都能取得 root，動態 flag 只能防止新人互相抄 flag，真正的管控方式是 writeup 與口頭確認。
4. 匯入預覽存在 api 的記憶體中，保留 30 分鐘，所以 api 重新啟動後，必須重新預覽。
5. web app 只回應 `WEB_ALLOWED_HOSTS` 列出的 Host 名稱（預設為 `localhost:3000,127.0.0.1:3000`），目的是防止 DNS rebinding。如果要用別的名稱連到這台 VM，請在 `challsmith.env` 加上該名稱（以逗號分隔），其他 Host 會收到 421。
6. web app 只有一個帳號，而且它以 CTFd 的管理者帳號登入 CTFd，所以兩邊的密碼必須同步。
7. 題目有 instance 啟動失敗時（例如監聽位址不在這台 VM 上，或是 image 拉不下來），刪除該題目可能會留下它其他執行中的 instance（chall-manager v0.6.7）。清理頁的 instance 步驟、重新開機，或 `sudo ./cleanup.sh --instances-only` 都可以移除它們。
