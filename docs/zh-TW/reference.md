[English](../en/reference.md) | 繁體中文

# 參考

這一頁寫給不用 web app、改在 CTFd 管理介面手動建立題目的出題者，以及需要查 `additional` 各個鍵、想知道 flag 怎麼傳進 container 的人。一般的流程請看[出題](authoring.md)。

## 手動建立題目

1. 先 build 題目 image 並推到本機 registry，例如 `docker build -t localhost:5000/challsmith/my-chall:v1 .` 與 `docker push localhost:5000/challsmith/my-chall:v1`。用 `aps`（或其他 docker 群組的使用者）執行。`tests/e2e/fixtures/` 目錄裡有可以直接使用的題目。
2. 在 CTFd 進入 Admin、Challenges，建立類型為 `dynamic_iac` 的題目，名稱、分類、說明與分數照一般題目填寫。
3. scenario 填 `registry:5000/challsmith/scenarios/single:v1` 或 `registry:5000/challsmith/scenarios/multi:v1`。
4. 依下面的表格填入 `additional` 的鍵。`image` 或 `services` 裡的 image 就是步驟 1 推送的那個，以 `localhost:5000/...` 表示。
5. 不要建立靜態 flag。plugin 會同時接受靜態 flag 與 instance 的 flag，建立靜態 flag 之後，所有人都能用同一個字串過關。

## 題目 image 怎麼讀 flag

每個 container 都會拿到環境變數 `FLAG`，例如 `CTF{php_strcmp_array_3f9a1c07e2b84d65}`，格式是 flag 範本、底線，再接上 instance 的 identity（chall-manager 產生的 64 位元亂數）。

- 不論 flag 範本多短，不同 instance 拿到相同 flag 的機率都極低。
- instance 存在期間 flag 不會變，管理者還能從提交的 flag 看出它屬於哪個 instance。
- 每個 instance 的 flag 都不同，同一位新人刪掉 instance 再重開，也會拿到新的 flag。
- image 裡不能包含 flag，由 entrypoint 或程式在啟動時讀取 `FLAG`，例如寫成 `/flag.txt` 或寫進資料庫。
- multi 題目的每個服務都會拿到 `FLAG`，服務的 `env` 裡若也設了 `FLAG` 會被覆蓋。

## single 的鍵

| 鍵 | 說明 | 預設 |
|---|---|---|
| `image` | 完整的 image 位置，例如 `localhost:5000/challsmith/my-chall:v1` | 必填 |
| `flag` | flag 範本的內文，例如 `php_strcmp_array` | 必填 |
| `port` | container 內部的服務 port（1-65535） | `80` |
| `protocol` | `http` 產生 `http://<host>:<port>`，`tcp` 產生 `nc <host> <port>`。監聽位址是預設的 `0.0.0.0` 時，`<host>` 是 VM 的 IP（沒有偵測到時是佔位字樣 `VM-IP`），只有 `127.0.0.1` 會是 `localhost`，其他情況就是該位址本身 | `http` |
| `flag_prefix` | flag 外層的格式，結果為 `CTF{...}` | `CTF` |
| `memory` | 記憶體上限，整數加上 `m` 或 `g`，例如 `256m`、`1g` | `256m` |
| `cpus` | CPU 上限，大於 0 的數字 | `0.5` |

`flag_prefix` 是空的時候（包含這個版本之前、欄位留空就存檔的舊題目），會改用 scenario 的預設值 `CTF`，所以這類題目重新發佈之後，產生的 flag 是 `CTF{...}`。在 CTFd 手動建立、沒有 `flag_prefix` 的題目也一樣是 `CTF`。

## multi 的鍵

`flag`、`flag_prefix`、`protocol`、`memory` 與 `cpus` 的意義同 single，資源上限套用在每個 container。`services` 必填，內容是一個放著清單的 JSON 字串：

```json
[
  {"name": "web", "image": "localhost:5000/challsmith/sqli-1-web:ab12", "port": 80, "entry": true},
  {"name": "php", "image": "localhost:5000/challsmith/sqli-1-php:ab12"},
  {"name": "db",  "image": "mariadb:11", "env": {"MARIADB_ROOT_PASSWORD": "x"}}
]
```

| 服務欄位 | 說明 |
|---|---|
| `name` | 必填，只能用小寫字母、數字與 `-`，不可重複，同時也是其他服務連線用的 network alias。 |
| `image` | 必填。 |
| `entry` | 必須剛好有一個服務設為 `true`，只有它會發佈，port 隨機分配並綁在設定的監聽位址（預設 `0.0.0.0`）。 |
| `port` | 入口服務必填（1-65535）。 |
| `env` | 選填，額外的環境變數。 |
| `mount` | 選填，格式為 `{"from": "<來源服務>", "path": "<絕對路徑>"}`，可加上 `"rw": true`，規則同編輯頁的「掛載」（見[掛載另一個服務的資料夾](authoring.md#掛載另一個服務的資料夾)）。每個 instance 各有一個 volume，內容來自來源服務的 image 在該路徑的檔案，這個服務預設以唯讀方式掛載，`rw` 為 true 時改為讀寫。 |
| `wait` | 選填，`true` 時會等這個 container healthy，它的 image 必須有 `HEALTHCHECK`，否則 instance 會失敗（見[等候容器 healthy](authoring.md#等候容器-healthy)）。發佈時會依 image 自動設定。 |
