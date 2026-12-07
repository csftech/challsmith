# 題目監聽位址與 VM IP 顯示

## 目的

學員會在另一台 Kali VM 對題目發動攻擊，CTFd 則仍由 `ops` 在 challsmith VM 裡開啟。目前 instance 的 port 只綁在 `127.0.0.1`，CTFd 顯示的連線位址是 `http://localhost:<port>`，從 Kali 連不到。

這次讓出題者在 web app 設定 instance 的監聽位址，預設 `0.0.0.0`，CTFd 改為顯示 VM 網卡的 IP。VM 之後會整台匯出給新人，每個人的 IP 都不同，所以 IP 在每次開機時偵測，不寫進題目。

不做的事：IPv6、網路變動時即時更新 IP、讓 CTFd 或 web app 或 registry 對外（三者維持只綁 `127.0.0.1`），以及讓 Kali 開啟 CTFd。

## 做法比較

監聽位址怎麼傳到 scenario：

- A（採用）：放在主機目錄 `/etc/challsmith/net/` 的檔案裡，api 寫入監聽位址，開機腳本寫入 VM IP，chall-manager 以唯讀方式掛載這個目錄，scenario 每次建立 instance 時讀取。設定立刻對之後建立的 instance 生效，不必更動 CTFd 上的題目。
- B：發佈時寫進每題的 `additional`。儲存設定時要逐題 PATCH CTFd，chall-manager 會逐題更新題目與執行中的 instance，題目多時很慢，中途失敗還會留下一半新、一半舊的狀態。先前跟使用者描述的是這個做法，設計時改採 A，原因如上。

VM IP 怎麼取得，使用者已選定開機時偵測並寫成檔案。另外考慮過的兩種做法是 scenario 開一個 host network 的 container 查詢，以及顯示 `<VM IP>` 讓學員自己代換。

## 已在 VM 上驗證的前提

1. scenario 執行時的程序（`pulumi`、`pulumi-language-go`、`pulumi-resource-docker`）與 chall-manager 位在同一個 mount namespace，所以掛進 chall-manager 的目錄，scenario 讀得到。
2. VM 上的 Docker 29 會把「連往 VM 自己的 IP、非 loopback」的連線 DNAT 到 container 的 IP 與 port。以暫時的 container 實測，ops 防火牆看到的出口介面仍是 `lo`，比對到的卻是改寫後的 port，所以 container port 是 80 的 instance，`ops` 從 VM 連 `<VM IP>:<port>` 是通的，container port 是 3000 或 5000 的 instance（`node-nextjs`、`python-flask` 範本）則被擋 web app 與 registry 的規則擋下。

## 設計

### 主機目錄

`/etc/challsmith/net/` 由 root 擁有，目錄權限 755，檔案 644，內含兩個檔案：

- `host-ip`：一行 IPv4 位址，由開機腳本寫入。
- `listen`：一行 IPv4 位址，由 api 寫入。檔案不存在或內容空白時視為 `0.0.0.0`，所以升級後不必另外初始化。

chall-manager 以唯讀方式、api 以可寫方式掛載這個目錄，container 裡的路徑同樣是 `/etc/challsmith/net`，主機與兩個 container 都用同一個路徑。api 可寫的掛載方式與現有的 `/etc/challsmith/secrets` 相同，不增加 api 的權限（它本來就有 Docker socket）。掛整個目錄而不是單一檔案，因為兩邊都以「寫暫存檔再 rename」的方式更新，單檔掛載在檔案被置換後會繼續看到舊內容。

### 偵測 VM IP

新增 `infra/boot/host-ip.sh`：

- 以 `ip -4 -o addr show scope global` 列出位址，排除 `docker0`、`br-*`、`veth*`，取第一個。
- 最多等 30 秒讓位址出現。仍然沒有時刪除 `host-ip`，避免顯示上一次的舊 IP，並以 0 結束。
- 寫入時先寫暫存檔再 rename。

現有的 `challsmith-boot-reset.service` 加上 `ExecStartPre=-/opt/challsmith/infra/boot/host-ip.sh`，在開機與每次 Docker 啟動時、清除 instance 之前執行，前面的 `-` 讓它失敗時不影響清除。install.sh 安裝時也執行一次，裝完不必重開機，因此不另外新增 systemd unit。

開機時本來就會清除所有 instance，所以開機後建立的 instance 一定拿到新的 IP，新人匯入 VM 後第一次開機就正確。開機後 DHCP 換了 IP 的話，要重開機或重新啟動該服務，新建立的 instance 才會顯示新 IP。

### scenario

`infra/scenarios/internal/scenario` 新增一個函式，從指定目錄讀出監聽位址與 CTFd 要顯示的主機名稱，single 與 multi 共用：

- 監聽位址：讀 `listen`，檔案不存在或空白時為 `0.0.0.0`。內容不是 IPv4 時回傳錯誤，api 會先驗證，只有手動改檔案才會發生。
- 顯示的主機：監聽位址是 `127.0.0.1` 時為 `localhost`，是 `0.0.0.0` 時為 `host-ip` 的內容（檔案不存在或內容不是可用的 IPv4 時為佔位字樣 `VM-IP`），其他情況就是監聽位址本身。
- single 與 multi 的 `Ip` 改用監聽位址，`ConnectionInfo` 多收主機名稱參數，取代寫死的 `localhost`。
- 目錄路徑為常數 `/etc/challsmith/net`，測試改傳暫存目錄。

### api

- `GET /settings/network` 回傳 `{"listen": "0.0.0.0", "host_ip": "192.168.56.20"}`，沒有偵測到 IP 時 `host_ip` 為 `null`。
- `PUT /settings/network` 接收 `{"listen": "..."}`，去掉前後空白後以 `ipaddress.IPv4Address` 驗證並正規化。IPv6 或其他字串回 400，通過時以暫存檔加 rename 寫入 `listen`，回傳內容與 GET 相同。
- 目錄位置由設定 `NETWORK_DIR` 決定，預設 `/etc/challsmith/net`，測試改用暫存目錄。
- 發佈或清理進行中也可以修改，因為設定只影響之後建立的 instance。

### web app

導覽列新增「設定」（`/settings`），頁面目前只有「題目連線」一個區塊：

```
題目連線
  監聽位址  [ 0.0.0.0        ]  [儲存]
            0.0.0.0：從其他機器（例如 Kali）也連得到
            127.0.0.1：只有這台 VM 連得到
            也可以填這台 VM 的某個 IP
  偵測到的 VM IP：192.168.56.20
  CTFd 會顯示：http://192.168.56.20:<port>
```

- 「CTFd 會顯示」依輸入框內容即時更新，規則與 scenario 相同。
- 儲存成功後提示：執行中的 instance 維持原本的位址，新人重新啟動 instance 或題目重新發佈後才會套用。
- 輸入的不是 IPv4 位址時顯示提示。輸入特定 IP 且不等於偵測到的 VM IP 時顯示警告，提醒 instance 可能無法啟動，VM 匯出後 IP 也會改變，要交給新人的 VM 請用 `0.0.0.0`。
- 新增 `frontend/app/api/settings/network/route.ts` 轉送到 api，寫法比照 `settings/git`，並補上 en 與 zh-TW 的訊息。

### ops 防火牆

依前提 2，`ops` 在 VM 裡點 CTFd 上的 `http://<VM IP>:<port>` 時，container port 是 3000 或 5000 的題目會開不了。`ops-firewall.nft` 擋 web app 與 registry 的規則改為比對連線原本的目的 port：

```
meta skuid "ops" oifname "lo" meta l4proto tcp ct original proto-dst { 3000, 5000 } reject with tcp reset
```

規則數量不變，也沒有新增放行規則，意思變成它原本要表達的「`ops` 撥的 port 是 3000 或 5000 就拒絕」。instance 的對外 port 由 Docker 從 32768 以上隨機分配，不會撞到這兩個 port。已在 VM 上以暫時載入的方式實測：

| `ops` 從 VM 連 | 現行規則 | 修改後 |
|---|---|---|
| `127.0.0.1:<port>`，container port 80、3000、5000 | 通 | 通 |
| `<VM IP>:<port>`，container port 80 | 通 | 通 |
| `<VM IP>:<port>`，container port 3000、5000 | 擋 | 通 |
| container IP | 擋 | 擋 |
| `127.0.0.1` 與 `<VM IP>` 的 3000、5000 | 擋 | 擋 |
| `127.0.0.1:8000` 的 CTFd | 通 | 通 |

`aps` 仍然連得到 `127.0.0.1:3000` 的 web app。這是資安相關的改動，由 ops 隔離檢查與最後的完整資安檢測把關。

### 升級

install.sh 本來就會重建 scenario 並重新啟動 chall-manager，所以升級後已發佈的題目不必重新發佈，新建立的 instance 就依預設綁在 `0.0.0.0`。

## 測試

- Go：讀取函式的各種情況（沒有檔案、空白、IPv4、IPv6 或亂碼、loopback、`0.0.0.0` 有無 `host-ip`、指定 IP），以及 single 與 multi 的 `Ip` 和連線資訊。
- 後端：GET 與 PUT 的驗證、正規化與寫檔。
- 前端：「CTFd 會顯示」的預覽規則寫成純函式並加測試，另外跑型別檢查與 build。
- `host-ip.sh`：在 VM 上確認會排除 Docker 的介面。
- e2e：`test_instance_ports_bound_to_localhost_only` 改成檢查預設綁在 `0.0.0.0`（只有 IPv4）且連線資訊是 VM IP，接著設成 `127.0.0.1`，確認新的 instance 綁在 `127.0.0.1` 並顯示 `localhost`，測試結束時還原設定。
- `tests/ops-isolation.sh`：`ops` 連得到 instance 的 `<VM IP>:<port>`，包括 container port 是 3000 與 5000 的 instance，仍然連不到 container IP、registry、web app 與 chall-manager。
- 資安面向由逐項審查與最後的整個分支審查涵蓋，並以 VM 上的 ops 隔離檢查驗證。使用者的完整資安檢測規定只適用於 12/3 檢視報告的修正，這個功能不另外做。

## 文件

README 的英文與中文版都要更新：架構圖、「Security notes」中「所有 port 只綁 127.0.0.1」的敘述（instance 的 port 預設改為對外），以及設定頁的用法。

## 實作後的修正

最終審查後依下列決定修改，以下內容優先於前面的段落：

- CTFd plugin 以 HTML 插入連線資訊，含角括號的佔位字樣會被瀏覽器當成標籤而消失，所以沒偵測到 IP 時的佔位字樣是 `VM-IP`。
- `localhost` 只會解析成 `127.0.0.1`，所以只有監聽 `127.0.0.1` 時顯示 `localhost`，其他 `127.x` 位址顯示位址本身。
- 特定 IP 在 VM 匯出後會失效，設定頁與 README 都提醒要交給新人的 VM 使用 `0.0.0.0`，後端仍接受任何 IPv4。

## 交給實作者決定

後端 route 與 service 的檔案放法、前端元件怎麼拆，比照現有程式的慣例即可。
