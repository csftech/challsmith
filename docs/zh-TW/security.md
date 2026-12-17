[English](../en/security.md) | 繁體中文

# 安全性

這一頁寫給審查或維運這台 VM 的人，說明安全模型涵蓋哪些範圍，包括哪些 port 對外開放、`ops` 如何被限制，以及這台 VM 不能防範什麼。

## 信任模型

- `ops` 不在 docker 群組，`/opt/challsmith` 的權限是 750，`challsmith.env` 是 600。
- chall-manager 掛載了 `docker.sock`，等同於這台 VM 的 root 權限，所以這台 VM 只適合拿來做用完即丟的訓練。
- `api` 掛載了 `docker.sock`，所以登入 web app 就等於取得這台 VM 的 root 權限。因此防火牆同樣擋住 `ops` 連往 3000 port，而且防火牆載入失敗時，`ops` 帳號會維持過期狀態。
- Alpine 上沒有 `ops` 帳號，也沒有 web app，Docker Compose 以 root 執行。學員擁有整台 VM，從主控台就能取得 root，那裡的防護是 instance 防火牆、禁止連外的防火牆與 AppArmor。

## 對外開放的 port

平台服務（CTFd、web app、registry）只綁在 127.0.0.1，Alpine 上的 CTFd 則綁在所有位址（`0.0.0.0:8000`），讓學員從自己的 Kali VM 連進來，那裡也沒有 web app。

instance 的 port 預設綁在 `0.0.0.0`，同一個網段的機器都連得到。

可以在設定頁修改監聽位址（見[設定頁](authoring.md#設定頁)），例如改成 `127.0.0.1` 只允許本機連線。instance 刻意留有漏洞，在不受信任的網路上請把監聽位址設為 `127.0.0.1`，或改用 host-only 網路。

## ops 防火牆

VM 本身連得到 container 的網路，所以用 nftables 的 `inet challsmith_ops` 表限制 `ops`（`/etc/challsmith/ops-firewall.nft`，開機時由 `challsmith-ops-firewall.service` 載入）。

- `ops` 的對外連線預設全部拒絕，只有 loopback 例外（只比對 `ops` 擁有的 socket，其他使用者不受影響）。
- 規則先讓 `ops` 回應別人連進來的連線（見下方 reverse shell 那一項），再拒絕 `ops` 主動連進 Docker bridge（`docker0`、compose 網路的 `br-*` 與 instance 網路的 `chal-*`）的連線，以及連往本機所有位址上 registry port 5000 與 web app port 3000 的連線，接著放行其餘的 loopback，最後拒絕所有其他流量。
- 比對 3000 與 5000 時看的是 `ops` 實際撥出的 port（`ct original proto-dst`），而不是轉換後的 port，所以 `ops` 仍然連得到 container port 是 3000 或 5000 的 instance 的對外 port，直接連 3000 或 5000 則依然被拒絕。
- Docker 會在這道過濾之前，把連往 VM 自己位址與對外 port 的連線轉換掉，但過濾時看到的仍然是 loopback 流量，所以 bridge 的規則比對不到，規則必須用撥出的 port。
- `ops` 仍然連得到 127.0.0.1:8000 的 CTFd、instance 的 port（127.0.0.1 經過 Docker 以 root 執行的 port proxy，VM 自己的位址則經過 Docker 的位址轉換），以及 Burp proxy 這類本機監聽的服務。
- 少了這道防火牆，`ops` 就能呼叫不需登入的 chall-manager API 讀到每個 instance 的 flag、讀取 redis 裡的 CTFd session，或是推一個 scenario 到 registry，讓 chall-manager 帶著 `docker.sock` 執行。
- 預設拒絕也會擋掉軟體的遙測與更新檢查（Burp、Firefox）。DNS 查詢仍會經由本機的 stub（127.0.0.53，由其他使用者執行）解析，所以 `ops` 查得到名稱卻連不上。
- `ops` 只能回應 instance 主動連進來的連線：這個例外只涵蓋從 `chal-*` instance bridge 送出的回應封包（`ct direction reply ct state established,related`），所以學員在 VM 上用 `nc -lvnp 4444` 這類指令監聽，就接得到 instance 送來的 reverse shell。`ops` 仍然不能主動連 container，`ops` 自己發起的連線，`chal-*` 的 instance bridge 也還在拒絕清單裡。本機 loopback 上的 client（127.0.0.1、`::1`，以及在 VM 內撥往 VM 自己位址的連線）仍然得到 `ops` 監聽的回應，只有 3000、5000 與 8000 例外。`ops` 不能再做的，是回應 VM 外的主機（例如 NAT 網段），或 `docker0` 與 `br-*` 上的 container。它也不能在 `::1` 的 3000、5000 或 8000 提供服務（compose 只把這些 port 開在 127.0.0.1，如果 `ops` 在那裡架假的 web app、registry 或 CTFd，會接到用 `::1` 解析 `localhost` 的 client）。`ops` 仍然以 client 的身分使用 8000 的 CTFd。
- reverse shell 要連到 VM 在 NAT 網段的位址（`ip addr` 看得到的 192.168.x.y），或學員電腦在這個網段的位址，不能連 172.x 的 bridge 閘道位址（見[題目 instance 的防火牆](#題目-instance-的防火牆)）。
- 代價是 `ops` 在這台 VM 上無法連上網際網路，不能瀏覽網頁，也不能使用 Burp 的 BApp Store 與更新或 Firefox 附加元件，公司內部網路同樣連不到。

防火牆採失敗即關閉：`challsmith-ops-firewall.service` 先讓 `ops` 帳號過期，規則載入成功後才解鎖，所以載入失敗時 `ops` 無法登入（`aps` 不受影響）。

Docker 會把每個 instance 專屬的 `challenge-*` 網路與 compose 網路隔開，`tests/ops-isolation.sh` 會驗證這點（見[測試](development.md#測試)）。

這道防火牆要靠 Docker 預設的 userland proxy 才能運作。如果在 `daemon.json` 設了 `"userland-proxy": false`，loopback 上連往對外 port 的流量會被轉進 bridge，`ops` 連 CTFd 也會被擋，所以請維持預設值。

## 題目 instance 的防火牆

每個題目 instance 都有自己的 Docker 網路，bridge 介面名稱是 `chal-` 加上由 instance identity 算出的 10 個十六進位字元（單一 container 的題目也不再使用 Docker 預設的 bridge）。nftables 的 `inet challsmith_instances` 表（`/etc/challsmith/instance-firewall.nft`，由 `challsmith-instance-firewall.service` 在 Docker 之前載入，Alpine 上則是 OpenRC 服務 `challsmith-firewall`）只比對從 `chal-*` bridge 進來的流量，所以 build 與平台 container 不受影響。

放行的流量：

- 回應連進 instance 的連線（玩家）的封包。
- 同一個 instance 內部的流量，例如 php 連 `db`。
- 目的位址在 192.168.0.0/16 的流量，包含 VM 自己的 NAT 位址（只限 Ubuntu Desktop，見下文）、學員的電腦、同一個網段的其他 VM、NAT 閘道，以及閘道後面的其他 192.168 網路。

擋掉的流量：

- 來源位址不屬於該 instance 網路的封包（反向路徑檢查，偽造的來源位址送不出去）。
- 外網與所有其他內網範圍。公司 proxy 與 Nexus 在 10.0.0.0/8，所以 instance 也連不到它們。
- 經 bridge 閘道位址連主機，例如 `172.x.0.1` 上的 sshd。
- 主機的 TCP port 8000、3000 與 5000（CTFd、web app 與 registry，它們本來就只開在 127.0.0.1）。
- 其他 Docker 網路。
- port 53，包含直接問 NAT 閘道的 DNS 查詢。
- 所有 IPv6。

因為 VM 自己的 NAT 位址在 192.168.0.0/16 之內，Ubuntu Desktop 上的 instance 仍然連得到 VM 上綁在所有位址的服務，例如 sshd，出題者也因此能在 VM 上監聽，測試 reverse shell。其他 instance 對外開的 port 也一樣：Docker 讓各 instance 的網路彼此隔離，但別的 instance 對外開的 port，仍然連得到 VM 的 NAT 位址上的那個 port。

Alpine 上的 `challsmith-firewall` 還會載入 `inet challsmith_instance_host` 表（`/etc/challsmith/instance-host.nft`），所以不論 DHCP 給 VM 的是哪個位址，instance 都連不到 VM 本身的任何服務，但仍然連得到 192.168.0.0/16 裡的其他機器，reverse shell 要連到 Kali 這類機器。instance 經由 VM 的位址連對外的 port 也會被擋，不論是別的 instance 還是自己的 port，所以同一個 instance 裡請改用服務名稱互連，例如 `http://web`。

外部 DNS 另外用第二個方法擋。Docker 內建的 DNS 會從主機送出往上游的查詢，防火牆看不到，所以每個 instance container 的 Docker `dns` 都設成 `127.0.0.1`，並加上解析器選項 `timeout:1 attempts:1`。這樣外部名稱約一秒內就會查不到（不加選項的話，C 函式庫的解析器要等 5 秒），instance 內的服務名稱（例如 `db`）照常解析。

Docker 只在規則表已載入時才會啟動，因為 `docker.service` 的 drop-in 會先確認規則表存在，所以開機或 Docker 重新啟動之後，沒有規則就不會有 instance 在執行，重新載入規則也不會重新啟動 Docker。不過這項確認只在 Docker 啟動時進行，Docker 執行期間，`nft flush ruleset`、`nft delete table inet challsmith_instances`，或是用 Ubuntu 預設的 `/etc/nftables.conf`（開頭就是 `flush ruleset`）啟動或重新啟動 `nftables.service`，都會刪掉規則表，執行中的 instance 會一直不受限制，直到規則重新載入為止。清空整個規則集也會刪掉 Docker 自己的規則與 `ops` 防火牆，所以請不要以預設設定啟用或啟動 `nftables.service`。恢復規則的方法見 [Docker 起不來](troubleshooting.md#docker-起不來)。

Alpine 上由 OpenRC 服務 `challsmith-firewall` 在 boot runlevel 載入這兩張規則表，Docker 需要這個服務（`/etc/conf.d/docker` 的 `rc_need`），所以規則載入失敗時，Docker 不會啟動。請不要啟用 Alpine 內建的 `nftables` 服務，它載入的 `/etc/nftables.nft` 開頭是 `flush ruleset`，會清掉 instance 防火牆與禁止連外的防火牆。

Docker 預設的位址池設為 172.16.0.0/12 切成 /24（`install.sh` 寫入 `/etc/docker/daemon.json`，並保留其他設定），所以 instance 的網路不會落在 192.168.0.0/16 之內，否則放行規則會連帶放行連到閘道與其他 Docker 網路的流量。升級到這一版時，Docker 會因為這個設定重新啟動一次，執行中的 instance 會像重新開機時一樣被重設。

可以用 `sudo tests/ops-isolation.sh` 驗證（見 [ops 隔離檢查](development.md#ops-隔離檢查)）。

## 禁止連外的防火牆

在 Alpine 上，`finalize.sh` 會打開 nftables 的 `inet challsmith_lockdown` 表（`/etc/challsmith/lockdown.nft`），之後每次開機，`challsmith-firewall` 都會在 instance 防火牆之後載入它。從此 VM 本身與平台的 container 只連得到：

- loopback。
- 192.168.0.0/16，也就是 VMware NAT 網段與它後面的 192.168 網路，學員的 Kali VM 就在這裡。
- 172.16.0.0/12，也就是 Docker 的網路，平台服務之間在這裡互連。
- DHCP，讓 VM 保有自己的位址。

回應的封包照常通過，其他目的地一律丟棄，IPv6 也一樣。連進來的連線不受限制，所以 Kali 連得到 8000 的 CTFd 與 instance 的 port，SSH 也維持系統原本的設定。instance 仍然受 instance 防火牆限制，不會因為這張表多連到任何地方，所以 instance 可以 reverse shell 到 192.168.0.0/16 的 Kali，但連不到網際網路。

## Alpine 的 AppArmor

Ubuntu 預設就啟用 AppArmor，Alpine 的核心雖然有 AppArmor，卻沒有預設啟用。所以 Alpine 上 `install.sh` 的最後一步會安裝 `apparmor` 套件，把它的服務加進 boot runlevel，並在 `/etc/default/grub` 的核心參數 `lsm=` 加上 `apparmor`（保留原本已啟用的安全模組），再重新產生 GRUB 的設定，重新開機之後 AppArmor 才生效。Docker 在每次啟動 container 時才決定要套用哪個 profile，所以重新開機之後，每個 container 都會套用 Docker 預設的 `docker-default`，包括安裝時建立的平台 container，以及之後的每個 instance。

## web app 登入

只有 `challsmith.env` 裡的一個帳號，以固定時間比對。

- session 是放在 `HttpOnly`、`SameSite=Strict` cookie 裡的隨機 token，效期 12 小時，資料庫只存它的 BLAKE3 雜湊值，所以拿到資料庫也無法登入。
- 瀏覽器只會連到 `web`，由 `web` 代為呼叫 `api`，而 `api` 除了登入以外的每個端點都會自己驗證 session，所以擋住請求的並不是只有 `web`。
- 寫入請求的 `Origin` 其 host 必須與請求的 `Host` 相同，而且這個 `Host` 必須在 `WEB_ALLOWED_HOSTS` 內，`Host` 不在其中的請求會被拒絕。
- 瀏覽器也無法連到 `/api/auth/*` 這些路由。

## Nexus 帳密

只存放在 `/etc/challsmith/secrets/nexus.credentials`（root、`0600`），不會出現在 `challsmith.env`、`/opt/challsmith`、image layer、build 參數或發佈記錄。

發佈前清理會刪除這個檔案，之後要再 build，需要把檔案放回去並執行 `sudo ./install.sh`。compose 的 build secret 預設是空檔案，所以手動執行 `docker compose up --build` 會從官方來源 build，要套用 Nexus 請執行 `sudo ./install.sh`。

## 題目 build 使用公司 proxy

發佈時，掛載 proxy secret 的題目 build 步驟會拿到公司 proxy 的設定，可以經由 proxy 連上外部網路（見[在自己的 Dockerfile 使用公司 proxy](authoring.md#在自己的-dockerfile-使用公司-proxy)）。`GIT_SSL_NO_VERIFY=true` 時，這些步驟裡的 git 也會略過 TLS 檢查。這些 secret 只是把設定交給步驟，build 的網路並不會擋 proxy，步驟只要知道 proxy 的位址，一樣能使用它。題目內容會從 web app 的管理員直接進到 build，也會經由 Git 同步與備份匯入，從控制這些來源的人進到 build。Git 同步與備份匯入也會改動 Dockerfile 與 `composer.json`，所以不是管理員寫的內容，也可能在 build 時使用 proxy。含帳密的 proxy 網址絕不會交給題目 build，`https_proxy` secret 會是空的，發佈記錄也會說明，所以沒有任何 build 讀得到帳密。build 拿到的 proxy 一律不含帳密，所以這類步驟能做的，就是經由它連上外部網路。其他輸出裡若出現 proxy 的密碼，發佈記錄仍會遮蔽。執行中的題目 container 則照舊拿不到 proxy，也連不到它（見[題目 instance 的防火牆](#題目-instance-的防火牆)）。

## 匯出 VM 之前

請先執行清理（見[交付 VM](release.md)）。`sudo ./cleanup.sh` 會在 `api` container 內執行清理指令並要求確認。

在 Alpine 上，`release.sh` 會在所有題目都發佈成功後執行清理，`finalize.sh` 再執行一次，接著清掉交付的 VM 不該留下的東西（見[在 Alpine 上發佈](release.md#在-alpine-上發佈)）：

- `challsmith.env`、`/etc/conf.d/docker`、`/etc/challsmith/secrets` 裡的 `upstream_*` proxy 檔案、api container 裡的 proxy 和 Nexus 設定，以及 `setup-alpine` 寫下的 `/etc/profile.d/proxy.sh`，因為交付的 VM 連不到它們，proxy 的網址也可能含有帳密。`/etc/apk/repositories` 裡以 `NEXUS_APK_URL` 開頭的來源，會改回 Alpine 官方的 CDN。
- 執行 `install.sh` 的資料夾，以及 root 的 shell history。
- 已刪除的檔案留在磁碟上的內容，zerofree 會把根目錄沒有使用的區塊寫成零。

Nexus 帳密在清理時就已經刪除，challsmith 也不會存下私有 repo 的 Git 帳密，`finalize.sh` 還會刪掉 root 的 shell history，否則在 console 打的 `export CHALLSMITH_GIT_TOKEN=…` 會留在裡面。api 與出題資料庫（裡面有題目的檔案）會留在交付的 VM，因為開機時要經由 api 重設 instance，而 VM 上雖然沒有 web app 可以連到它們，取得 VM root 權限的人仍然讀得到。

## 已知限制

「拿到 vmdk 的人都能取得 root」這類限制，列在[已知限制](troubleshooting.md#已知限制)。

供應鏈方面的注意事項寫在[安裝](install.md)。Burp Suite 的安裝檔沒有驗證（[安裝](install.md#安裝-1)）。Pulumi plugin 的 checksum 只能發現檔案損毀，擋不住被入侵的下載來源（[Pulumi docker plugin](install.md#pulumi-docker-plugin)）。`GIT_SSL_NO_VERIFY` 會讓 CTFd plugin 的 clone 與 Pulumi plugin 的下載略過 TLS 檢查，掛載 proxy secret 的題目 build 步驟裡的 git 也一樣，而 http 的 Nexus 會以明碼傳送帳密（[Nexus 套件來源](install.md#nexus-套件來源)）。
