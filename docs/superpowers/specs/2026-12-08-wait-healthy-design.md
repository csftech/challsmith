# 容器 healthy 之後才給連結

## 目的

`nginx-php-db` 的題目有時會在 MariaDB 還在初始化時就出現連結，學員打開時，php 已經在回應，DB 卻還連不上，頁面直接顯示 DB 錯誤訊息。原因是 chall-manager 只要確認每個容器都已經在跑，就把連結交給 CTFd，不會等容器裡的服務準備好。MariaDB 第一次啟動時會先跑初始化 SQL，這段時間不接受網路連線。

這次改成：image 有 HEALTHCHECK 的容器要先變成 healthy，instance 才算建好。CTFd 會一直顯示啟動中，等 DB 初始化完才給連結。

## 已在 VM 上驗證的前提

1. `mariadb:11` 內建的 `healthcheck.sh --connect --innodb_initialized`，在跑初始化 SQL 的期間（暫時的伺服器不開網路）一直是 starting，初始化完成、用 TCP 查得到初始化寫入的資料時才變成 healthy，實測約 5 秒。
2. Pulumi docker provider 的 `wait` 選項會等容器 healthy，但容器沒有 healthcheck 時會直接出錯，所以不能對所有容器一律開啟（`wait_timeout` 預設 60 秒）。

## 做法比較

- A：只改範本，php 的 entrypoint 先等 db 連得上才啟動 php-fpm。連結還是會先出來，那幾秒學員會看到 nginx 的 502 頁面。
- B（採用）：平台等有 HEALTHCHECK 的容器 healthy 才給連結。要判斷哪些容器有 HEALTHCHECK，有三種方式：
  - B1（採用）：發佈時自動檢查每個服務的 image 有沒有 HEALTHCHECK。出題者只要在 Dockerfile 寫 HEALTHCHECK，不用另外設定。
  - B2：題目設定多一個開關。出題者要同時記得寫 HEALTHCHECK 和打開開關，兩邊不一致時 instance 會啟動失敗。
  - B3：healthcheck 寫在 `challenge.yml`，由情境程式設定。編輯頁要多一組欄位，也和 Dockerfile 的寫法重複。

使用者選擇 B。B1 是我的判斷：不需要新的設定，也不會出現兩邊不一致的情況。

## 目標與不做的事

- 目標：有 HEALTHCHECK 的容器 healthy 之後才給連結。`nginx-php-db` 範本的 db 預設帶 HEALTHCHECK。沒有 HEALTHCHECK 的題目行為不變。
- 不做：不調整容器的啟動順序（理由見設計第 2 點）、不在 `challenge.yml` 或編輯頁新增設定、既有題目不自動加上 HEALTHCHECK。

## 設計

1. 發佈（後端）
   - 每個服務的 image 建置或鏡像完成後，檢查它的設定。有 HEALTHCHECK、而且不是 `NONE` 的服務，在送給情境程式的服務設定帶上 `"wait": true`，其他服務不帶這個鍵。
   - 直接使用現成 image 的服務一樣檢查。該 image 不在本機時，先拉下來再檢查。
   - 只有 multi 情境的服務設定會帶 `wait`。single 情境這次不處理（見「不在這次範圍」）。
   - `wait` 不影響 `content_hash`。HEALTHCHECK 寫在 Dockerfile，改動 Dockerfile 本來就會改變 hash。
2. 情境程式（Go，multi）
   - `Service` 多一個 `Wait bool`（JSON `wait`，可省略）。為 true 時，容器設定 `Wait: true` 和固定的 `WaitTimeout`。
   - 連結在所有資源建立完成後才產生，所以有 `wait` 的容器 healthy 之前，CTFd 不會拿到連結。
   - 不調整啟動順序。讀寫掛載時，db 掛的是 php 的資料夾，php 必須先啟動才能把內容放進共用的 volume，這種情況下 php 本來就不能等 db。php 提早啟動不會被學員看到，因為連結還沒給出去。啟動時就要連 DB、連不上就結束的程式，仍要自己重試，文件會說明。
   - 等候逾時（容器變成 unhealthy 或超過時間）時，instance 建立失敗，CTFd 會顯示錯誤。
   - 舊的情境 image 會忽略 `wait`，行為和現在相同。需要重建情境 image，`install.sh` 會重建，清理頁也有重建按鈕。
3. 範本 `nginx-php-db`：db 的 Dockerfile 加上 HEALTHCHECK，使用 MariaDB 內建的 `healthcheck.sh --connect --innodb_initialized`，啟動期間每秒檢查一次（`--start-interval`），之後放慢。範本說明同步更新。
4. 文件（英文與正體中文）
   - authoring：有 HEALTHCHECK 的服務會等 healthy 才給連結，啟動會多花這段時間。逾時會讓 instance 啟動失敗。容器的啟動順序不保證。
   - 既有的 `nginx-php-db` 題目要自己在 db 的 Dockerfile 加上同一行 HEALTHCHECK，文件附上這一行。
   - reference：情境的 `services` 設定多一個可省略的 `wait`，給手動建立 CTFd 題目的人參考。

## 留給實作決定

- `WaitTimeout` 的值：實作時先確認 chall-manager 與 CTFd 外掛建立 instance 的逾時，取一個比它們短、又足夠 MariaDB 跑完較大初始化 SQL 的固定值。
- 檢查 image 設定的方式與寫法、HEALTHCHECK 各參數的實際數值、文件段落的位置與措辭。

## 不在這次範圍

single 情境、調整啟動順序、在編輯頁顯示哪些服務會等候。

## 測試

- 後端：
  - 有 HEALTHCHECK 的服務帶 `"wait": true`，沒有的、或是 `NONE` 的不帶。
  - `build_additional` 的輸出符合上述規則。
  - 直接使用現成 image 的服務也會檢查。
- 情境（Go）：設定解析接受 `wait`。用 pulumi mock 確認有 `wait` 的容器設定了 `wait` 與 `waitTimeout`，沒有的容器兩者都不設。
- 範本 smoke：db 容器在初始化完成後變成 healthy。
- VM：
  - 原地升級安裝後，e2e 全數通過（`nginx-php-db` 的測試會實際等 db healthy）。
  - 開一個 `nginx-php-db` 的 instance，拿到連結的當下 db 已經 healthy，頁面沒有 DB 錯誤，並記錄等候多花的時間。
  - HEALTHCHECK 一直失敗的題目，instance 會在逾時後啟動失敗，而且不留下容器。
  - 沒有 HEALTHCHECK 的題目（例如 `php` 範本）照常啟動。
