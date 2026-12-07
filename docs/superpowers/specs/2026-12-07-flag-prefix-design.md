# 預設 flag prefix 設定與 APS 改為 CTF

## 目的

flag 的外層格式（prefix）目前寫死為 `APS`，每題建立時填入，出題者只能逐題修改。使用者希望在設定頁設定一次，之後新建立的題目都用這個 prefix，並把專案裡現有的 `APS` 全部改成 `CTF`。

## 使用者已決定的事

- 範圍採選項 A：程式預設值、測試與文件都改成 `CTF`，資料庫裡已經存在、存著 `APS` 的題目不動，要改由出題者在編輯頁自行修改。
- 文件裡的截圖一併重拍。
- 設計內容（2026-12-07 確認）如下。

## 做法

設定存在 api 的資料庫（`settings` 表），寫法比照現有的 Git 設定。只有 api 在建立題目時會用到它，scenario 不需要讀，所以不像監聽位址那樣寫成檔案。

## 行為

- 設定頁新增「題目預設值」區塊，裡面一個「flag prefix」欄位，預設 `CTF`。
- API：`GET/PUT /settings/challenge-defaults`，回傳 `{"flag_prefix": "CTF"}`。
- 從範本建立新題目時，prefix 取自這個設定。編輯頁的 prefix 欄位保留，個別題目仍可另外改。
- 之後修改設定不影響已經建立的題目。
- prefix 限定英數字、`_`、`-`，長度 1 到 32，設定頁、編輯頁儲存與匯入題目時都套用同樣的檢查。

## APS 改成 CTF 的範圍

- 程式預設值：`backend/app/schemas/challenge_schema.py`、`backend/app/services/template_service.py`、`infra/scenarios/internal/scenario/config.go`。沒寫 prefix 的匯入題目，以及在 CTFd 手動建立的題目，都會得到 `CTF`。
- 測試：後端、Go、e2e、`tests/templates-smoke.sh`。
- 文件：`docs/en/reference.md` 與 `docs/zh-TW/reference.md`、`infra/ctfd/index.md` 的 `APS{...}`、出題說明（補上設定頁的 flag prefix 用法）。
- 新人說明（`infra/ctfd/index.md`，中英文）補上 Renew：題目環境倒數時可以按 `Renew` 延長時間（使用者 2026-12-07 同意補上，介面選單語言不另外處理）。
- 截圖：`docs/images/` 的八張全部重拍，讓編輯頁的 prefix 欄位顯示 `CTF`，各張圖也保持同一批示範資料。

## 順序

等文件重組的 PR 合併後，從新的 `main` 開分支實作，文件與截圖只改一次。
