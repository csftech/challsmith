# Git 匯出與請求大小的資安修正

## 目的

檔案管理功能的資安檢測找到幾個既有問題，這次一併修正：

- **高風險，已重現**：Git 匯出會把遠端分支 checkout 到工作目錄，再把題目檔案寫進去，然後執行 `git add -A` 與 `git status`。
  - 遠端在 `<dir>/<slug>` 放 symlink 時，寫入會跟著 symlink 落到 API 容器的任意位置（以 root 身分）。
  - 題目裡存有完整的 `.git` 目錄時（例如來自第三方的 zip 或備份），`git status` 會進入這個內嵌 repo，執行它設定的 `core.fsmonitor` 指令。已在 API 容器內重現。容器掛載 `docker.sock`，等於能控制主機。
- **低風險**：
  - 所有 JSON API 路由都在檢查 session 之前讀取並解析 body。網頁後端只檢查 cookie 是否存在，Next 的 proxy 最多先緩衝 10 MB。
  - 送出大型回應期間，請求的資料庫連線一直被佔用。

## 設計

1. Git 匯出改用 git 底層指令建立 commit，完全不使用工作目錄：
   - 不 checkout、不 clean，不在工作目錄寫檔，也不執行 `git add`、`git status`、`git commit`。
   - 以遠端分支（沒有遠端分支時用空樹）為基礎，移除要匯出或已刪除的題目資料夾，寫入每個檔案的 blob，產生新的 tree 與 commit，再推送這個 commit。tree 和遠端相同時不建立 commit（沿用現在「沒有變更」的結果）。做法可以用暫時的 index 檔加 `hash-object`／`update-index`／`write-tree`／`commit-tree`，或用 `git fast-import`。
   - 推送與錯誤處理、`push=False` 的行為、token 遮蔽、逾時、序列化鎖都維持現狀。
2. git 無法儲存或不該儲存的路徑，匯出時跳過並回報，不讓整個匯出失敗：
   - 任何一段是 `.git`（不分大小寫）的路徑。
   - 會和其他路徑形成「同一個路徑既是檔案又是資料夾」的路徑。
   - 含控制字元的路徑。
   - 匯出結果多一個 `skipped`（排序過的 `<slug>/<path>` 清單），網頁的同步頁面在有跳過時列出它們，並說明這些檔案仍保留在備份檔中。
   - 有檔案被跳過的題目，同步基準（`sync_hash`）改用實際寫進 Git 的那部分檔案計算。這些題目會顯示「本機有變更」，之後從 Git 匯入時分類為 `db_changed`，絕不會刪除被跳過的檔案。
   - 題目本身仍可以存放 `.git` 目錄（例如「洩漏 .git 目錄」類型的題目），發布與備份照常包含它。
3. API 對 JSON 路由加上請求大小上限：
   - 以 ASGI middleware 實作。`Content-Length` 超過 1 MiB 時直接回 413（`code: "body_too_large"`），沒有 `Content-Length` 的分塊傳輸邊讀邊計數，超過時回 413。
   - 三條大檔案路由（`/challenges/{slug}/upload`、`/challenges/{slug}/files/...`、`/sync/archive/preview`）不套用這個上限，它們已經先檢查 session，再用自己的上限讀取。
   - 網頁後端把 Next 的 `experimental.proxyClientMaxBodySize` 設為 `1mb`，三條大檔案路由本來就不經過 proxy，不受影響。
4. 送出大型回應前先釋放資料庫連線（rollback）：讀取檔案、備份下載、打包下載、備份預覽。

## 不做

- multipart 每個部分的標頭沒有上限：只有已登入的管理員能觸發，屬於自己對自己的阻斷，接受這個風險。
- Git 匯入已經用 `ls-tree`／`archive` 讀取並擋掉 symlink 與子模組，不需要改。

## 測試

- 後端：
  - 匯出含 `shared/.git/...`（內嵌 repo，`core.fsmonitor` 指向會建立標記檔的指令）的題目：匯出成功，標記檔不存在，Git 內容不含 `.git` 路徑，`skipped` 列出它們。
  - 遠端分支在 `<dir>/<slug>` 放 symlink 指向工作目錄外的目錄：匯出成功，外部目錄沒有被寫入或刪除，推上去的 tree 裡該題目是一般資料夾。
  - 舊資料的檔案與資料夾同名、含控制字元的路徑：被跳過，其他檔案照常匯出。
  - 有檔案被跳過的題目匯出後，從 Git 預覽分類為 `db_changed`，套用後被跳過的檔案仍在。
  - 既有的匯出、推送、改名與刪除測試全部通過。
  - 1 MiB 上限：超過時回 413，在上限內正常，分塊傳輸超過時回 413，三條大檔案路由不受影響，未登入的超大 JSON 請求在解析前就被擋下。
- 前端：typecheck、node 測試、build。
- VM：原地升級安裝、e2e 全數通過，再對 VM 上的本機 bare repo 實際做一次 Git 匯出與匯入。
