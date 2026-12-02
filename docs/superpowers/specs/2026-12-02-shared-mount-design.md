# 共用資料夾改為執行時掛載

## 目的

`nginx-php-db` 範本的網站 `shared/app/` 目前會分別 COPY 進 nginx 和 php 兩個 image。兩份內容相同，但疊在不同的 base 上，Docker 會把它們當成兩層分別存放，本機 registry 與 Docker 的 image 儲存區又各存一份，所以每題的網站內容實際存了四次。網站帶有字型、圖片時，每題可能多出幾十 MB。VM 之後要整台提供給新人使用，image 越大，匯入 VM 就越久。

這次改成只有一個服務的 image 帶網站內容，其他服務在實例執行時掛載它，網站內容只存一份。順便解決上一版留下的限制：PHP 在執行時寫入的檔案（例如上傳題），nginx 現在也看得到。

## 做法比較

- A（採用）：執行時掛載。只有來源服務（例如 php）的 image 帶內容，掛載方（例如 nginx）在實例啟動時唯讀掛載同一份資料。網站內容只存一份，也能共用執行時寫入的檔案，代價是要改範本格式、多容器情境的 Go 程式、範本與測試。
- B：讓 nginx 的 image 疊在 php 的 image 上（`FROM` php image 再裝 nginx），兩者共用底層。執行時不用改，但建置要先建 php 再把 tag 傳給 nginx，nginx 也跑在 php 的 base 上，而且無法共用執行時寫入的檔案。
- C：nginx 與 php-fpm 合併成一個容器。最省事，但失去服務分開的架構。

使用者選擇 A。

## 已在 VM 上驗證的前提

1. 空的 named volume 第一次掛到 image 裡有內容的路徑時，Docker 會把那些內容複製進 volume。
2. 一個容器在執行時寫入的檔案，另一個掛載同一個 volume 的容器看得到，以唯讀方式掛載的容器則不能寫入。
3. 複製時保留檔案的擁有者與權限。

## 設計

1. 資料
   - `ServiceSpec` 新增 `mount: str | None`，格式為 `<來源服務>:<絕對路徑>`，例如 `php:/app`，表示「在執行時唯讀掛載來源服務在這個路徑的內容」。
   - 驗證（`ChallengeMeta` 層級）：來源必須是同一題的另一個服務、不能掛自己、來源本身不能再有 `mount`（不支援鏈）、路徑是絕對路徑且正規化後不變、不能是 `/`、不含 `..`，而且只能包含英數字、`.`、`_`、`-` 與 `/`（Docker 的掛載格式用 `:` 當分隔符，所以不能出現 `:`），也只有 `multi` 情境可以使用。任何服務都可以當掛載方（包括直接使用現成 image 的服務），因為掛載只發生在執行時。
   - `dump_challenge_yml` 與 `content_hash` 在 `mount` 為 `None` 時省略這個欄位，做法和 `shared` 相同，所以既有題目的 `challenge.yml`、Git 匯出內容與狀態都不變。
2. 建置：`mount` 不影響建置與 image hash。掛載方不需要 `shared/`，它的 Dockerfile 也不再 COPY 網站。來源方照舊以 `shared: true` 取得 `shared/`，在 Dockerfile 把網站 COPY 到要分享的路徑。
3. 部署（多容器情境，Go）
   - 後端 `build_additional` 在服務設定裡帶出 `"mount": {"from": "php", "path": "/app"}`。
   - 情境程式為每一組不同的（來源服務、路徑）建立一個 named volume，名稱包含實例的 identity（例如 `challenge-<identity>-<來源>-<序號>`），所以每個玩家的實例各有一份，彼此看不到對方執行時寫入的檔案。
   - 來源容器以讀寫方式掛上這個 volume，容器建立時，Docker 會把來源 image 在該路徑的內容複製進 volume。掛載方容器以唯讀方式掛在同一個路徑，並依賴來源容器，確保內容先複製好。
   - 實例刪除時先刪容器，再刪 volume。
   - 情境的設定解析套用和後端相同的驗證，沒有 `mount` 的服務行為完全不變，既有題目不受影響。
   - 情境 image 需要重建：`install.sh` 原本就會重建，清理頁也有重建按鈕。
4. 範本 `nginx-php-db`
   - web：拿掉 `shared: true`，加上 `mount: php:/app`；Dockerfile 只 COPY `default.conf`。
   - php、db 不變：php 照舊 `COPY shared/app/ /app/`，db 照舊 `COPY shared/db/`。
   - 範本說明改成網站只放在 php 的 image，nginx 在執行時唯讀掛載。
   - 既有的 `nginx-php-db` 題目不自動轉換，維持複製的做法。
5. 前端編輯頁：每個服務列多一個「掛載」設定，包括下拉選單（不掛載，或同一題的其他服務）與路徑欄位（選了來源才出現，預設 `/app`）。來源服務在表單裡被改名或刪除時，清掉失效的掛載。新增文字有英文與正體中文翻譯。
6. 文件：README（英文與中文）說明掛載的用途、寫法，以及和 `shared` 的差別。也補充一點：PHP 要在執行時寫入檔案時（例如上傳題），來源方的 Dockerfile 要把那個資料夾的擁有者改成 PHP 執行的使用者（例如 `www-data`），nginx 就會在執行時看到新檔案。另外提醒：來源 image 在掛載路徑沒有內容時，volume 會是空的。範本表格同步更新。

## 不在這次範圍

一個服務掛載多個來源、鏈式掛載、掛載主機路徑、既有題目自動轉換、單容器情境。

## 留給實作決定

volume 的序號與命名細節、Go 程式建立容器的順序寫法、編輯頁控制項的排版。

## 測試

- 後端：
  - `mount` 驗證：成功的例子，以及來源不存在、掛自己、鏈式、相對路徑、`/`、含 `..`、單容器情境，各自失敗。
  - `mount` 為 `None` 時，`challenge.yml` 與 `content_hash` 不變（既有的固定 hash 測試仍要通過）。
  - `mount` 經過 `challenge.yml` 來回轉換後不變（Git 匯出與備份都會保留）。
  - `build_additional` 帶出 `mount`，由 `nginx-php-db` 建立的題目，web 有 `mount: php:/app` 且沒有 `shared`。
- 情境（Go）：設定解析（含各種錯誤），並用既有的 pulumi mock 確認會建立 volume、來源以讀寫掛載、掛載方以唯讀掛載並依賴來源容器、沒有 `mount` 時不建立 volume。
- 前端：typecheck、node 測試、build。
- 範本 smoke：用 docker volume 模擬，php 掛 `vol:/app`、web 掛 `vol:/app:ro`，確認 `/`、css、第二個 PHP 檔與 404 都正確，並在 php 容器裡建立一個新檔，nginx 能立刻回傳它（證明執行時共用）。
- VM：
  - 原地升級安裝後，e2e 全數通過，`test_multi_template_publish` 會走真正的 chall-manager 實例。
  - 發布一個含約 20 MB 資產的 `nginx-php-db` 題目，比較 web image 的大小：新版不會隨網站內容變大。
  - 既有題目照常可以發布與開實例。
