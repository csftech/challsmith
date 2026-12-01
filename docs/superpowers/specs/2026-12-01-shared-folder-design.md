# 共用資料夾

## 目的

多容器題目的每個服務只用自己的 `services/<服務>/` 建 image，服務之間無法共用檔案。以 `nginx-php-db` 範本為例，nginx 的 image 裡只有設定檔，拿不到 PHP 原始碼裡的 css、字型這類靜態檔，只好把所有請求都轉給 `/app/index.php`，出題者上傳一包含多個 PHP 檔與靜態檔的原始碼就跑不起來。這次新增共用資料夾，讓出題者在網頁上決定哪些服務共用同一份檔案，並把 `nginx-php-db` 改成能直接放進一般 PHP 原始碼的範本。

## 做法比較

- A：nginx 與 php-fpm 合併成一個容器。只改範本，但失去 nginx 與 php 分開的架構。
- B（採用）：每題一個共用資料夾，每個自行建置的服務可以勾選是否使用。改動較大，但保留分離架構，也能讓 db 讀到同一包檔案裡的初始化 SQL。
- C：同一份原始碼分別上傳到兩個服務資料夾。不用改程式，但很容易改了一邊忘了另一邊。
- D：用 PHP 腳本代替 nginx 回傳靜態檔。行為和真正的 nginx 不同，出 nginx 相關題型時會失真。

使用者選擇 B，並要求由出題者在網頁上決定共用的組合，例如 db 與 php 共用，或三個服務都共用。範本裡的 db 改成自行建置，也由使用者決定。

## 設計

1. 資料
   - 題目檔案多一個頂層資料夾 `shared/`，和 `services/` 並列。
   - `ServiceSpec` 新增 `shared: bool = False`，存在 `challenge.yml`。只有自行建置的服務（沒有 `image`）可以設為 `true`，有 `image` 又設 `shared: true` 時驗證失敗。
   - `dump_challenge_yml` 在 `shared` 為 `false` 時省略這個欄位，`content_hash` 計算時也略過值為 `false` 的 `shared`。升級後既有題目的 `challenge.yml`、Git 匯出內容與狀態（已發布、有變更）都維持不變。
2. 檔案路徑
   - 讀、寫、刪除與上傳都接受 `shared/` 底下的路徑（`service_path` 擴充），其他路徑的限制不變。
   - 移除服務時的孤兒檔案判斷只看 `services/`，`shared/` 不受影響。沒有任何服務勾選時，`shared/` 照樣保留，發布時忽略。
3. 建置
   - 勾選 `shared` 的服務，建置內容裡會多一個 `shared/` 子資料夾，內容是題目的 `shared/` 整份，Dockerfile 以 `COPY shared/... ...` 取用。檔案權限沿用目前的 `0644`／`0755`。
   - 服務資料夾裡也有 `shared/` 開頭的路徑（`services/<服務>/shared/...`）時，該服務的發布失敗，記錄裡列出衝突的路徑，不靜默覆蓋。
   - image tag 用的 `service_hash` 在服務勾選時把 `shared/` 的檔案一起算進去。改了共用檔案，只有勾選的服務會產生新 tag 並重新建置，沒勾選的服務 tag 不變。
4. 範本
   - `template_service.instantiate` 把範本目錄頂層的 `shared/` 對應到題目的 `shared/`，其他檔案照舊對應到 `services/`。
   - `nginx-php-db` 改成以下內容：
     - `shared/app/`：網站根目錄，原本的 `index.php` 移到這裡。出題者把 PHP 原始碼上傳到「共用資料夾」的子資料夾 `app`。
     - `shared/db/init.sql`：資料庫第一次啟動時執行的範例 SQL，建立一個範例資料表，並註明 `FLAG` 環境變數也會傳進 db 容器，要把 flag 寫進資料庫可以改用 `.sh` 腳本。
     - `web`：`COPY shared/app/ /app/`。nginx 以 `/app` 為根目錄，目錄請求依序找 `index.php`、`index.html`，靜態檔直接回傳，`.php` 結尾且檔案存在時交給 php-fpm（`SCRIPT_FILENAME` 用 `$document_root$fastcgi_script_name`），其他找不到的路徑回 404。保留目前在請求時才解析 `php` 主機名的寫法。
     - `php`：`COPY shared/app/ /app/`，其餘維持（`pdo_mysql`、`mysqli`、`clear_env = no`、把 `FLAG` 寫到 `/flag.txt`）。
     - `db`：新增 `Dockerfile`，`FROM mariadb:11` 並 `COPY shared/db/ /docker-entrypoint-initdb.d/`。`template.yml` 的 db 拿掉 `image`，三個服務都設 `shared: true`，環境變數維持原樣。
     - 網站與 SQL 放在不同子資料夾，nginx 只拿到 `shared/app/`，不會把可能含有答案的 SQL 當成靜態檔送出。
     - `shared/app/` 或 `shared/db/` 裡的檔案全部刪光時，對應服務的 `COPY` 找不到來源，建置會失敗，發布記錄會顯示 docker 的錯誤。README 註明這兩個子資料夾至少要留一個檔案。
   - 範本說明改成「nginx、PHP-FPM 與 MariaDB，三個 container，共用資料夾放網站與初始化 SQL」之類的文字。
5. 前端
   - 編輯頁的服務設定每一列多一個「共用資料夾」勾選框。填了 image 的服務不能勾選，填入 image 時自動取消勾選。
   - 檔案列表顯示 `shared/` 底下的檔案，可以和服務檔案一樣選取、編輯與刪除。
   - 「上傳到」下拉選單多一個「共用資料夾」選項，搭配子資料夾欄位，zip 與單一檔案都可以上傳到這裡。
   - 新增的文字有英文與正體中文翻譯。
6. 文件：README 英文與中文版的撰寫步驟說明共用資料夾，範本表格更新 `nginx-php-db` 的說明。

## 不在這次範圍

- 搬移檔案或資料夾，之後另外處理。
- 多個共用資料夾，或讓每個服務只取共用資料夾的一部分，需要時由 Dockerfile 只 COPY 需要的子資料夾。
- 既有的 `nginx-php-db` 題目不自動轉換，維持原來的內容。

## 留給實作決定

共用資料夾在檔案列表裡怎麼呈現（和服務資料夾並列即可）、`init.sql` 範例資料表的內容，以及衝突檢查的錯誤訊息文字，都由實作時決定。

## 測試

- 後端：
  - `shared` 預設為 `false`，有 `image` 又設 `shared: true` 時驗證失敗。
  - `challenge.yml` 在 `shared` 為 `false` 時不出現這個欄位，既有題目的 `content_hash` 不變。
  - `shared/` 路徑可以寫入、刪除與上傳（zip 與單一檔案），`services/` 與 `shared/` 以外的路徑仍被拒絕。
  - 建置內容只在勾選時包含 `shared/`，`services/<服務>/shared/...` 與共用資料夾衝突時發布失敗並列出路徑。
  - `service_hash` 只在服務勾選時隨共用檔案改變。
  - 由 `nginx-php-db` 建立的題目，`shared/app/index.php` 與 `shared/db/init.sql` 存在，db 沒有 `image` 且三個服務都勾選。
  - Git 匯出與匯入、備份還原都保留 `shared/` 與 `shared: true`。
- 前端：typecheck、node 測試（兩種語言的翻譯鍵一致）、docker build。
- 範本 smoke（`tests/templates-smoke.sh`）以含 `shared/` 的建置內容建置 `nginx-php-db` 的三個 image，確認以下項目：
  - `/` 回 200，另一個 PHP 檔會被執行。
  - `shared/app/` 裡的 css 回 200，`Content-Type` 為 `text/css`。
  - 不存在的路徑回 404。
  - db 裡有 `init.sql` 建立的資料表。
- VM：
  - 原地升級安裝後，既有題目的狀態不變。
  - 以 `nginx-php-db` 建立題目，把含多個 PHP、css 與子資料夾的 zip 上傳到共用資料夾的 `app`，發布並開啟實例，用 Playwright 確認首頁、另一個 PHP 頁面與 css 都正常，勾選框與上傳選項的中英文文字也正確。
  - e2e 全數通過。
