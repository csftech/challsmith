# 掛載模式（ro／rw）

## 目的

多容器題目的掛載目前固定是唯讀，例如 `nginx-php-db` 的 nginx 唯讀掛載 php 的 `/app`，可以出 LFI 類的題目。出題者還想出另一類題目：學員先取得 MySQL 的寫檔能力，把檔案寫進 php 的網站目錄，再讓 php 執行它，取得作業系統指令權限。要做到這一點，db 必須以讀寫方式掛載 php 的 `/app`。

這次讓每個掛載可以選 `ro`（唯讀）或 `rw`（讀寫），而且可以在編輯頁設定。

## 目標與不做的事

- 目標：掛載可以設定 `ro` 或 `rw`，預設 `ro`。既有題目的 `challenge.yml`、Git 匯出內容與 hash 都不變。
- 不做：`nginx-php-db` 範本不改。範本是所有新題目的起點，預設讓 db 寫得進網站目錄並不合適。一個服務掛多個來源、鏈式掛載、單容器情境，維持不支援。

## 做法比較

- A（採用）：沿用現有的掛載字串，在後面加上模式，寫成 `php:/app:rw`。不寫模式代表 `ro`，寫法和 Docker 一致，既有題目不用轉換。
- B：`ServiceSpec` 新增一個模式欄位。掛載和模式分在兩個欄位，還要檢查兩者是否一致，例如沒有掛載卻設了模式。
- C：把掛載改成物件（`from`、`path`、`mode`）。既有題目的 `challenge.yml` 全部要轉換格式。

使用者同意 A。

## 設計

1. 格式與驗證（後端 `challenge_schema.py`）
   - `mount` 可以寫成 `<來源服務>:<絕對路徑>` 或 `<來源服務>:<絕對路徑>:<ro|rw>`，其他模式字串一律拒絕。路徑規則不變，路徑裡本來就不能有 `:`，所以拆解不會有歧義。
   - 寫成 `:ro` 時，驗證後存成不帶模式的形式，和沒寫模式完全相同，所以 `challenge.yml` 與 hash 只會有一種唯讀寫法。
   - `ChallengeMeta` 層級的檢查（來源存在、不能掛自己、不支援鏈、只限 `multi`）照舊。
2. 發布：`build_additional` 送給情境程式的設定，讀寫時帶 `"rw": true`，例如 `{"from": "php", "path": "/app", "rw": true}`，唯讀時不帶這個鍵，和現在相同。
3. 情境程式（Go）：`Mount` 多一個 `RW bool`（JSON `rw`，可省略），掛載方容器的 `ReadOnly` 改成 `!RW`。來源容器照舊讀寫，volume 的建立與命名不變。同一組（來源、路徑）有多個掛載方時共用同一個 volume，各自依模式掛載。情境 image 需要重建，`install.sh` 原本就會重建。
4. 編輯頁：掛載列選了來源後，路徑欄位旁多一個下拉選單，選項直接寫 `ro`、`rw`，不翻譯，預設 `ro`。說明文字（`mountHint`）改成不再寫死唯讀，中英文都要改。

   ```
   db   [掛載 ▼ php]  [/app      ]  [ro ▼]  [移除]
   ```

5. 文件（英文與正體中文的 authoring、reference）：
   - 說明 `:rw` 的寫法與用途：讓掛載方寫進來源服務的資料夾，例如 db 把檔案寫進 php 的網站目錄。
   - 寫入權限：掛載方的程式以自己的使用者執行，例如 MariaDB 是 `mysql`。來源方的 Dockerfile 要讓這個使用者對目標資料夾有寫入權限，做法和現有說明的上傳資料夾相同。
   - MariaDB 寫檔要注意的設定（例如 `secure_file_priv`），以 VM 實測結果為準。

## 留給實作決定

拆解與組合掛載字串的寫法、Go 測試的寫法、文件段落的位置與措辭。

## 測試

- 後端：
  - `php:/app:rw` 驗證通過並原樣保留，`php:/app:ro` 存成 `php:/app`，`php:/app:xx`、`php:/app:rw:x`、`php:/app:` 失敗。
  - 唯讀掛載的 `challenge.yml` 與 `content_hash` 不變，既有的固定 hash 測試仍要通過。
  - `php:/app:rw` 經過 `challenge.yml` 來回轉換後不變。
  - `build_additional` 讀寫時帶 `"rw": true`，唯讀時沒有 `rw` 鍵。
- 情境（Go）：設定解析接受 `rw`。用 pulumi mock 確認 `rw` 的掛載方 `readOnly` 為 false，唯讀的掛載方照舊為 true。
- 前端：拆解與組合掛載字串的 node 測試（含 `rw`），以及 typecheck、build。
- VM：
  - 原地升級安裝後，e2e 全數通過。
  - 發布一題 db 以 `rw` 掛載 php `/app` 的 `nginx-php-db` 題目，開實例，在 db 用 `SELECT ... INTO OUTFILE` 寫一個 PHP 檔到 `/app`，再從網頁打開它，確認 php 會執行。nginx 照舊不能寫入。
  - 既有題目照常可以發布與開實例。
