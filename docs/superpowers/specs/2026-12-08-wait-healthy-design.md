# 容器 healthy 之後才給連結

## 目的

`nginx-php-db` 的題目有時會在 MariaDB 還在初始化時就出現連結，學員打開時，php 已經在回應，DB 卻還連不上，頁面直接顯示 DB 錯誤訊息。原因是 chall-manager 只要確認每個容器都已經在跑，就把連結交給 CTFd，不會等容器裡的服務準備好。MariaDB 第一次啟動時會先跑初始化 SQL，這段時間不接受網路連線。

這次改成：image 有 HEALTHCHECK 的容器，instance 會先等它 healthy 再給連結，最多等設定頁設定的秒數（預設 30 秒），等不到也照樣給連結。

## 已確認的前提

1. 在 VM 上實測：`mariadb:11` 內建的 `healthcheck.sh --connect --innodb_initialized`，在跑初始化 SQL 的期間（暫時的伺服器不開網路）一直是 starting，初始化完成、用 TCP 查得到初始化寫入的資料時才變成 healthy，約 5 秒。
2. 依上游原始碼：Pulumi docker provider 的 `wait` 在容器沒有 healthcheck 時會出錯，逾時時也不會移除已建立的容器，chall-manager v0.6.7 在部署失敗時也不會清掉它們。
3. chall-manager 的情境程式透過 `ctx.Export` 輸出連結，Pulumi 會等這個值算出來才結束部署，所以在產生連結的過程中等候，就能延後 CTFd 拿到連結的時間。chall-manager 已掛載 `/var/run/docker.sock`。

## 做法比較

- A：只改範本，php 的 entrypoint 先等 db 連得上才啟動 php-fpm。連結還是會先出來，那幾秒學員會看到 nginx 的 502 頁面。
- B（採用）：平台等有 HEALTHCHECK 的容器 healthy 才給連結。等候的方式有三種：
  - B-1：用 Pulumi docker 的 `wait`，等不到就讓 instance 失敗。失敗時已建立的容器會留下來，重新發佈時還會讓執行中的 instance 更新失敗，而 chall-manager v0.6.7 遇到 instance 更新失敗會當掉。不採用。
  - B-2（採用）：情境程式自己向 Docker 查健康狀態，等到 healthy、確定等不到或時間到，就照樣給連結。instance 不會因為等候而失敗，也不會留下容器。
  - B-3：沿用 B-1，另外定期清除沒有對應 instance 的容器。範圍最大，判斷錯時可能誤刪還在建立中的 instance。

使用者選擇 B-2，並要求等候上限不要寫死、要能在設定頁調整，預設值採用 30 秒。B-2 在部署時直接看容器有沒有 HEALTHCHECK，所以不需要在發佈時偵測，這是我的判斷。

## 目標與不做的事

- 目標：
  - image 有 HEALTHCHECK 的容器 healthy 之後才給連結，單容器與多容器題目都適用。沒有 HEALTHCHECK 的題目行為不變。
  - 等候上限在設定頁調整，0 到 120 秒的整數，預設 30 秒，0 代表不等候，存檔後新的 instance 立即套用。
  - `nginx-php-db` 範本的 db 預設帶 HEALTHCHECK。
- 不做：不調整容器的啟動順序、不在發佈時偵測 HEALTHCHECK、不在編輯頁顯示哪些服務會等候、既有題目不自動加上 HEALTHCHECK、不清除其他原因留下的容器。

## 設計

1. 設定（後端與設定頁）
   - 設定頁新增「instance 啟動」區塊，放一個秒數欄位：等候容器 healthy 的上限，0 到 120 的整數，預設 30，0 代表不等候。
   - 後端提供 `GET /settings/instance-start`，回傳 `{"wait_seconds": 30}`，以及 `PUT /settings/instance-start`，收 `{"wait_seconds": <整數>}`。不合規則時回 400，`code` 為 `invalid_wait_seconds`。
   - 值存成主機設定目錄 `/etc/challsmith/net` 裡的 `wait-timeout` 檔，內容是秒數。這個目錄也放監聽位址，api 可寫、chall-manager 唯讀掛載。寫入方式和 `listen` 相同，先寫暫存檔再改名，讀的一方不會看到寫到一半的檔案。檔案不存在、空白或內容不合規則時，一律當作 30。
   - 情境程式每次部署時讀取，所以存檔後新的 instance 立即套用，重新發佈時的 instance 更新也用新的值。
   - 上限定在 120 秒：重新發佈時，chall-manager 會在同一個請求裡更新所有執行中的 instance，後端最多等這個請求 300 秒。
2. 情境程式（Go，single 與 multi）
   - 所有容器建立之後、產生連結之前，每秒向 Docker 查一次每個容器的狀態。
   - 只有「還在執行、健康狀態是 starting」的容器會繼續等。沒有 HEALTHCHECK、已經 healthy、已經被 Docker 判定 unhealthy、已經停止或查詢失敗的容器，都不再等。
   - 等候上限到了，就不再等其餘的容器。
   - 不論結果如何都產生連結，instance 不會因為等候而失敗。沒等到 healthy 的容器，scenario 仍會用 Pulumi 警告留一行記錄，寫出服務名稱與原因。但 chall-manager v0.6.7 不會顯示 Pulumi 的警告，所以文件改請出題者看容器自己的 health 記錄。
   - 不使用 Pulumi docker 的 `wait`，也不調整啟動順序（掛載別人資料夾的服務本來就在來源之後建立）。
   - 舊的情境 image 不會等候。需要重建情境 image，`install.sh` 會重建，清理頁也有重建按鈕。
3. 發佈：撤銷先前加入的 HEALTHCHECK 偵測與送給情境程式的 `wait` 設定鍵。
4. 範本 `nginx-php-db`：db 的 Dockerfile 保留 `HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --start-interval=1s --retries=3 CMD ["healthcheck.sh", "--connect", "--innodb_initialized"]`。啟動期間每秒檢查一次，初始化完成後約 1 秒就會變成 healthy。
5. 文件（英文與正體中文）
   - authoring：
     - 等候的運作方式，以及設定頁的上限。
     - HEALTHCHECK 的寫法提醒：沒有 `--start-period` 時，第一次檢查要等一個 `--interval`（預設 30 秒），所以要像範本一樣設定 `--start-period` 與 `--start-interval`。base image 繼承的 HEALTHCHECK 也算，寫 `HEALTHCHECK NONE` 可以關掉。
     - 啟動順序不保證，只有掛載別人資料夾的服務一定在來源之後啟動，所以啟動時就要連其他服務的程式要自己重試。
     - 既有的 `nginx-php-db` 題目，在 db 的 Dockerfile 加上那一行再重新發佈。需要重建過的 scenario image。
     - 設定頁一節補上新欄位。
   - reference：移除先前加入的 `wait` 列。
   - troubleshooting：連結出現了服務卻還沒準備好時，檢查 HEALTHCHECK 與設定頁的上限，並用 `docker inspect` 看容器的 health 記錄（chall-manager 看不到警告）。

## 留給實作決定

程式結構與命名、文件段落的位置與措辭。檢查間隔固定為 1 秒。

## 不在這次範圍

調整啟動順序、在編輯頁顯示哪些服務會等候、清除其他原因留下的容器。

## 測試

- 後端：
  - 設定的讀寫：預設 30，0 與 120 可以儲存，121、-1、小數、字串與布林值被拒並回 `invalid_wait_seconds`（型別錯誤可由框架回 422）。
  - 檔案內容壞掉時讀到 30，寫入的檔案內容正確。
  - 撤銷偵測後，既有測試照常通過。
- 情境（Go）：
  - 讀設定檔：不存在、空白、壞掉、超出範圍時是 30 秒，`0` 與 `120` 正確。
  - 等候邏輯：healthy、沒有 HEALTHCHECK、unhealthy、停止、查詢失敗、逾時、上限 0 時完全不查詢。
  - mock 測試：single 與 multi 都把所有容器交給等候，連結照常產生，容器設定沒有 `wait`。
- 前端：秒數規則的 node 測試，以及 typecheck、build。
- 範本 smoke：db 變成 healthy 之後，查詢初始化資料只查一次就要成功。
- e2e：`test_multi_template_publish` 加一個查 DB 的頁面，拿到連結後第一次請求就要成功。
- VM：
  - 原地升級後，e2e 全數通過。
  - 初始化 SQL 加上 15 秒延遲的題目：拿到連結時，查 DB 的頁面第一次就成功，並記錄等候時間。
  - HEALTHCHECK 一直失敗的題目：照樣拿到連結，不留下多餘的容器。警告不會出現在 chall-manager 的記錄，實測只能用 `docker inspect` 看容器的 health 記錄。
  - 設定頁改成 0 之後新的 instance 不等候，再改回 30。
  - 沒有 HEALTHCHECK 的題目照常啟動。
