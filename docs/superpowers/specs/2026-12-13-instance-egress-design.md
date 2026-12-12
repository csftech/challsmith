# 題目 instance 的對外連線限制

## 目的

nginx-php-mongo 分支的資安檢查發現，題目 instance 連得到 VM 能連的任何位址，包括外網，而 ops 防火牆只限制 ops 帳號自己發出的連線，不管題目容器。使用者希望 instance 至少連不到 CTFd、web app 與外網，但部分題目要讓學員彈 reverse shell，所以 instance 往 VMware NAT 網段的連線要保留。

## 使用者已決定的事（2026-12-13）

- instance 不能連 CTFd、web app 與外網。
- 往 192.168.0.0/16 的連線要允許，讓學員接得到 reverse shell。使用者的說法是「內網至少 192.168.0.0/16 output 要允許（題目instance只能打到VMWare NAT 網卡的scope）」。
- 使用者同意以下方向（回覆「防火牆建議可以，照這個方向寫設計文件」）：
  1. scenario 為每個 instance 建立專屬網路，bridge 介面名稱用固定前綴，讓防火牆只比對題目的流量。
  2. 新增一份 nftables 規則，開機時由 systemd 載入。題目網路只放行 instance 內部的連線、回應玩家連進來的封包，以及目的地在 192.168.0.0/16 的連線，其餘一律拒絕。
  3. ops 防火牆加一條例外，讓 ops 能回應別人主動連進來的連線，學員在 VM 裡用 nc 就接得到 reverse shell。
  4. 擋掉 instance 往外的 DNS（port 53），避免經 VMware NAT 閘道的 DNS 代查做 DNS tunnel。
  5. 在 VM 上跑隔離測試。
- 實作排在 nginx-php-mongo 分支合併之後，另開分支。
- 公司 proxy 與 Nexus 都在 10.0.0.0/8，不在 192.168.0.0/16，所以規則檔用固定內容即可，不必依 `challsmith.env` 產生。
- 功能完成後要做資安檢查。

## 現況與驗證結果

2026-12-13 在 dev VM 上，從一個接在一般 bridge 網路的容器（跟現在的 instance 網路一樣）實測：

- CTFd（127.0.0.1:8000）、web app（127.0.0.1:3000）與 registry（127.0.0.1:5000）都只開在 VM 的 loopback。從容器連 VM 的 NAT 位址與 bridge 閘道位址的這三個 port 都不通，直接連每個平台容器的 IP 也不通，因為 Docker 會隔開不同的 bridge 網路。
- 外網連得到（github.com:443），資安檢查在真的 instance 上也得到同樣結果。
- 經 bridge 閘道位址連得到主機的 sshd。
- ops 在 VM 上開的監聽 port（綁 0.0.0.0）連不進來，同一個 port 改由 root 開就連得進來。原因是 ops 防火牆會拒絕 ops 的 socket 送進 `docker0` 與 `br-*` 的所有封包，包括監聽 socket 回應連線的封包，所以學員現在在 VM 裡接不到 reverse shell。
- VM 對外的位址是 192.168.0.0/16 裡的一個 /24（VMware NAT）。
- 單一容器的題目（`php`、`python-flask`、`node-nextjs`、`tcp`）跑在 Docker 預設的 bridge（`docker0`），而依 moby 內建 BuildKit 的寫法，題目 build 的 `RUN` 步驟也接在這個 bridge，composer 經 proxy 與 Nexus 的下載都走這裡，實作者要在 VM 上確認。多容器的題目（`nginx-php-db`、`nginx-php-mongo`）各自有一個 `challenge-<identity>` 網路，bridge 名稱由 Docker 決定（`br-` 開頭）。

## 做法

### 認出題目的網路

- `multi` 與 `single` 兩個 scenario 都為每個 instance 建立一個網路，名稱沿用 `challenge-<identity>`（`multi` 現在就是這樣），並以 Docker 的網路選項 `com.docker.network.bridge.name` 指定 bridge 介面名稱。名稱是固定前綴 `chal-` 加上由 identity 算出的短字串，總長不超過 Linux 介面名稱的上限 15 個字元，例如取 identity 的 SHA-256 前 10 個十六進位字元，同一個 identity 每次都得到同樣的名稱。
- `single` 的容器改接到自己的網路，不再用 Docker 預設的 bridge，對外的 port 照舊。附帶的好處是單一容器的 instance 之間不再共用 `docker0`，彼此也連不到了。
- 防火牆只比對介面名稱 `chal-*`，所以 build、平台本身的容器（compose 網路）與 Docker 預設的 bridge 都不受影響。
- Docker 預設的位址池在 172.17 到 172.31 用完後，會從 192.168.0.0/16 切出 /20 給新網路。每個 instance 都有自己的網路以後，instance 網路可能拿到 192.168 的位址，放行 192.168.0.0/16 的規則就會連帶放行連到自己閘道（也就是主機）與其他 Docker 網路的流量，Docker 的網段也可能蓋住真正的 192.168 網路。所以 `install.sh` 要把 Docker 的 `default-address-pools` 設成不含 192.168.0.0/16 的範圍，例如把 172.16.0.0/12 切成 /24，已經存在的網路不受影響，不過這個設定要重新啟動 Docker 才會生效，升級時執行中的 instance 會跟重新開機時一樣被重設。

### 防火牆規則

新增 nftables table `inet challsmith_instances`，規則檔放在 `/etc/challsmith/instance-firewall.nft`，載入方式比照 ops 防火牆，先刪掉整個 table 再重建，Docker 不會動到這個 table。規則只看從 `chal-*` 介面進來的封包，玩家連進 instance 的方向不受影響。

經主機轉送的封包（forward）依序比對：

1. 已建立或相關的連線（`ct state established,related`）放行，也就是回應玩家連線的封包，例如學員電腦經 VM 位址連進來的連線。
2. 出口也是 `chal-*` 的封包放行，也就是同一個 instance 內部的連線，例如 php 連 db。不同 instance 的網路之間照舊由 Docker 隔開。
3. 目的 port 是 53（TCP 與 UDP）的封包拒絕，擋掉容器直接查詢的外部 DNS（內建 DNS 的部分見「安全」一節）。
4. 出口是 `docker0` 或 `br-*` 的封包拒絕，也就是轉進其他 Docker 網路的流量，即使目的位址在 192.168.0.0/16 也一樣。
5. 目的位址在 192.168.0.0/16 的封包放行，涵蓋學員的電腦、同一個 NAT 網段的其他 VM 與 NAT 閘道。
6. 其他封包一律拒絕。TCP 回 reset，其他協定回 ICMP admin-prohibited，讓連線立刻失敗，不會卡到逾時。

送給主機本身的封包（input）依序比對：

1. 已建立或相關的連線放行，例如 Docker 的 userland proxy 把玩家從 127.0.0.1 連進來的連線轉給容器，容器回給主機的封包。
2. 目的 port 是 53 的封包拒絕。
3. 目的 port 是 8000、3000、5000（CTFd、web app、registry）的封包拒絕。這三個服務現在只開在 127.0.0.1，本來就連不到，這條規則讓它們以後就算改開在其他位址也一樣連不到。
4. 目的位址在 192.168.0.0/16 的封包放行，也就是 VM 自己在 NAT 網段的位址，學員在 VM 裡接 reverse shell 用。
5. 其他封包一律拒絕，包括經 bridge 閘道位址（`172.x.0.1`）連主機上的服務，例如 sshd。

instance 網路沒有啟用 IPv6。192.168.0.0/16 那條規則只比對 IPv4，所以 IPv6 封包都會落到最後的拒絕。

### ops 防火牆的調整

- 在 `docker0` 與 `br-*` 的拒絕規則之前，加上 `meta skuid "ops" ct state established,related accept`，ops 就能回應別人主動連進來的連線，例如 instance 連到 ops 在 VM 上開的 nc。ops 主動發起的新連線照舊被擋。
- 拒絕清單加上 `chal-*`。題目網路改了介面名稱以後，ops 仍然不能直接連容器的 IP，玩家照舊經由對外的 port 連 instance。

### 載入與失效時的行為

- 新增 systemd unit `challsmith-instance-firewall.service`（oneshot、RemainAfterExit），在 `docker.service` 之前載入規則。
- 失效時封閉：規則沒有載入時 Docker 不會啟動，也就不會出現不受限制的 instance。重新載入規則（例如升級時）不能重新啟動 Docker。
- `install.sh` 安裝並載入規則，`uninstall.sh` 停用並移除 unit，再刪掉 table。

### 既有 instance 與重新發佈

- 升級後，已經在跑的 instance 還在舊的網路上，要等題目重新發佈（執行中的 instance 會原地更新），或停止後重新啟動，才會換到受限制的網路。安裝程式在有 instance 執行中時要印出提醒。
- bridge 介面名稱只能在建立網路時指定，所以原地更新時網路要重建，容器也要跟著重建。這條路徑不能失敗，實作者要在 VM 上驗證。
- scenario 的參照（`:v1`）不變、只有內容更新時，chall-manager 在重新發佈時會不會對執行中的 instance 重新套用 scenario，要在升級驗收時確認。如果不會，安裝程式的提醒就改成請管理員停止並重新啟動 instance。

## 出題者與學員會看到的差異

- 題目容器連不到外網，也查不到外部網域名稱。需要從網路下載的東西要放在 build 階段，build 不受影響。
- 多容器題目的服務名稱（例如 `db`、`php`）照常解析，因為 Docker 內建的 DNS 直接回答，不必往外查。
- reverse shell 要連到 VM 在 NAT 網段的位址（`ip addr` 看得到的 192.168.x.y），或學員電腦在 NAT 網段的位址。連 bridge 閘道位址（`172.x.0.1`）會被擋。
- 學員在 VM 裡用 nc 監聽，就接得到 reverse shell，現在接不到。

## 安全

- 192.168.0.0/16 包含 VM 自己的 NAT 位址，所以 instance 仍連得到 VM 上綁在所有位址的服務，例如 sshd 的 22 port。CTFd、web app 與 registry 只開在 127.0.0.1，另外也有明確的規則擋住。
- 公司 proxy 與 Nexus 在 10.0.0.0/8，不在放行範圍內，所以 instance 連不到它們，也就沒辦法經由它們上外網或連公司內網。如果 VMware 主機的 vmnet8 位址上剛好跑著 proxy 之類的轉送服務，instance 仍然連得到，這在放行範圍的設計之內。
- 192.168.0.0/16 也包含 NAT 閘道之後的其他 192.168 網路，例如學員家中路由器的網段。這在使用者接受的範圍內，因為使用者說的是「至少」192.168.0.0/16。
- 外部 DNS 分兩條路擋。2026-12-13 在 dev VM 實測，Docker 內建 DNS 往上游的查詢由主機送出，不經過 instance 的 bridge，所以 port 53 的規則只擋得住容器直接問外部 DNS 伺服器，例如 VMware NAT 閘道（實測有規則時立刻失敗，沒有規則時查得到）。另一條路由 scenario 處理：每個容器的上游 DNS（Docker 的 `dns` 設定）設成 `127.0.0.1`，內建 DNS 就會在主機上問 127.0.0.1:53，那裡沒有服務，外部名稱立刻查不到（用 busybox nslookup 實測含啟動容器約 0.6 秒，但 musl 的解析器收到 SERVFAIL 後仍等滿自己的逾時，所以 php 的 `gethostbyname` 等 C 函式庫程式實測要 5.01 秒才失敗）。因此每個容器另外設解析器選項 `timeout:1 attempts:1`（實測外部名稱 1.00 秒失敗，同網路的服務名稱 0.000 秒解析），服務名稱照常由內建 DNS 直接回答。改用連不到的位址（例如 192.0.2.1）要等到逾時才失敗（實測 5.3 秒），所以不採用。如果主機日後在 127.0.0.1:53 跑了 DNS 服務，instance 就能經由它查外部名稱，隔離檢查會抓到。
- ops 的例外只放行回應的封包，ops 主動對外與對容器的新連線照舊被擋，附帶的效果是 NAT 網段上的主機也能連到 ops 在 VM 上開的監聽 port。
- 失效時封閉，規則沒載入就沒有 instance。
- build（`docker0`）與平台容器（compose 網路）不受影響，所以 Git 同步、composer 經 proxy 下載等照舊運作。

## 文件（中英文）

- security.md：新增「題目 instance 的防火牆」一節，說明允許與擋掉的範圍、DNS、reverse shell 要連的位址、失效時封閉，以及升級後既有 instance 要重新啟動，同時更新「ops 防火牆」一節（`chal-*` 與回應連線的例外）。nginx-php-mongo 分支在 install.md 與 security.md 寫了「題目容器連得到 VM 能連的任何位址」，也要一併改掉。
- authoring.md：題目容器沒有外網與外部 DNS、reverse shell 要連的位址，以及需要下載的東西放在 build。
- install.md 與 troubleshooting.md：新的 unit 與規則檔、怎麼查看規則（`nft list table inet challsmith_instances`），以及 Docker 沒有啟動時怎麼排查。
- development.md：測試段落的更新。

## 測試與驗收

- Go 單元測試：兩個 scenario 都建立網路並設定 bridge 介面名稱，前綴是 `chal-`，長度不超過 15 個字元，同一個 identity 的結果相同，不同 identity 的結果不同。`single` 的容器接在自己的網路，不再用預設的 bridge。
- 規則檔的語法檢查（`nft -c -f`）通過。
- 延伸 `tests/ops-isolation.sh`（在 VM 上以 root 執行）。現有的 `challenge-isocheck` 網路改用 `chal-` 開頭的 bridge 名稱，再檢查以下項目。每一項「不通」都要有對照，對照連得到才算數：
  - 外網（例如 github.com:443）不通，對照是 Docker 預設 bridge 上的容器。
  - VM 自己的 NAT 位址上，root 與 ops 開的監聽 port 都連得到（reverse shell）。
  - bridge 閘道位址上的 sshd 不通，對照是主機自己連得到。
  - VM 各個位址的 8000、3000、5000 都不通。
  - 外部名稱查不到，對照容器查得到。
  - 同一個網路內的連線照常，沿用現有的對照。
  - ops 仍然連不到 `chal-*` 網路上容器的 IP。
  - 從 instance 連其他 Docker 網路上的容器不通。
  - Docker 的位址池設定生效，新建的網路不會拿到 192.168 的位址。
- e2e 全部通過，涵蓋玩家連 instance、多容器的內部連線、等候 healthy 與重新發佈。
- 升級驗收：舊版的 instance 執行中時升級，重新發佈後 instance 換到 `chal-` 網路並正常運作。
- 解除安裝後，table 與 unit 都移除了。
- 最後做一次資安檢查，範圍是這份規則（forward 與 input 鏈、DNS、ops 的例外）、bridge 介面名稱的產生方式、失效時封閉的行為，以及 Docker 位址池的設定。

## 考慮過的做法

1. 採用：scenario 指定 bridge 介面名稱，nftables 只比對 `chal-*`。範圍精確，不碰 build 與平台容器，代價是兩個 scenario 都要改，既有 instance 要重新啟動。
2. 比對所有 `br-*`，只排除平台的 compose 網路。好處是之後建立的網路預設都受限，也不必改 `multi` 的網路，但 compose 網路的 bridge 名稱要固定下來，升級時得重建平台的網路，而且會連帶限制 VM 上其他用途的網路（例如測試用的網路），`single` 也一樣要搬離預設的 bridge。
3. Docker 的 internal 網路：完全沒有對外連線，可是 internal 網路不能對外發布 port，玩家也連不進來，不可行。
4. 在 Docker 的 `DOCKER-USER` 鏈加 iptables 規則：做得到，但會綁住 Docker 的 iptables 後端（Docker 之後可能改用原生 nftables），也和現有 ops 防火牆的 nftables 寫法不一致。
5. 關掉題目網路的 IP masquerade：外網的回應回不來，可是 192.168 網段的主機也沒有路徑回到容器，reverse shell 一樣會失效。

## 不做

- 個別題目的例外，例如某一題需要外網。
- 可以設定的允許範圍，固定是 192.168.0.0/16。
- IPv6 的對外連線。
- 記錄被擋的封包或發出告警。
- 限制 build 的網路。
- 改動 ops 帳號的其他限制。

## 我做的決定

- bridge 介面名稱的前綴是 `chal-`，後面接由 identity 算出的短字串。
- 失效時封閉：規則沒載入時 Docker 不啟動。
- input 鏈另外明確擋 8000、3000、5000。
- ops 的例外寫成 `ct state established,related`，並把 `chal-*` 加進 ops 的拒絕清單。
- 單一容器的題目也改用專屬網路。
- 每個容器的上游 DNS 設成 `127.0.0.1`，讓內建 DNS 查不到外部名稱。
- Docker 的位址池避開 192.168.0.0/16，代價是這次升級要重新啟動 Docker，執行中的 instance 會被重設。
- forward 鏈另外拒絕轉進其他 Docker 網路的封包。
- 實作排在 nginx-php-mongo 合併之後，分支名稱 `feat/instance-egress`。

## 留給實作者決定的

- 由 identity 算出短字串的方式與長度，只要總長在 15 個字元以內。
- nftables 鏈的 priority 與 reject 的類型。
- 失效時封閉的實作方式，例如 `docker.service` 的 drop-in，只要重新載入規則時不會重新啟動 Docker。
- 原地更新換網路時的 Pulumi 寫法，例如網路先刪後建，或改用新的資源名稱，只要在 VM 上驗證過。
- 隔離測試要放在 `ops-isolation.sh`，還是另外開一個檔案。
