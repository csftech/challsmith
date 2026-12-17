[English](../en/development.md) | 繁體中文

# 開發

這一頁寫給維護者與貢獻者，說明各服務如何配合、scenario 如何建置，以及如何執行測試與說明文件的檢查。架構圖在 [README](../../README_ZH-TW.md#系統架構)。

## 服務如何配合

平台服務只綁在 127.0.0.1。instance 的 port 預設綁在 0.0.0.0，同一個網段的機器都連得到。監聽位址可以在設定頁修改，見[設定頁](authoring.md#設定頁)。Alpine 上的 `install.sh` 會在安裝後的 `challsmith.env` 寫入 `CTFD_BIND=0.0.0.0`、空的 `COMPOSE_PROFILES` 與 `CTFD_INDEX=index-alpine.md`，所以 CTFd 在所有位址上監聽，屬於 compose profile `web` 的 web app 不會啟動，`ctfd-setup` 也改用 `infra/ctfd/index-alpine.md` 當作 CTFd 首頁。

另有防火牆擋住 `ops` 連往 container 與 registry（見[安全性](security.md)）。

題目 image 推到 `localhost:5000`，api 則以 `registry:5000` 把 scenario 推到同一個 registry，chall-manager 以 `registry:5000/...` 拉取兩者。

## scenario

兩個 scenario 以 Go 撰寫（Go 1.27、pulumi-docker v5.3.0），由 api 以 BuildKit build，並以 OCI artifact 推到 registry，安裝時由 `install.sh` 執行，之後也能按清理頁的重新建置按鈕。

按鈕重新建置的是 api image 內的 scenario 原始碼，所以修改 `infra/scenarios` 之後要重新執行 `sudo ./install.sh`。

- `registry:5000/challsmith/scenarios/single:v1` 在每個 instance 專屬的 Docker network 上啟動單一 container。
- `registry:5000/challsmith/scenarios/multi:v1` 在每個 instance 專屬的 Docker network 上啟動多個 container，其中一個是入口服務。

## 測試

### scenario 單元測試

scenario 的單元測試，在 build 用的同一個 container image 裡執行：

```
docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...
```

### shell 測試

`tests/*-test.sh` 用暫存檔與假的指令測試 shell 腳本，範圍包括安裝程式的函式、`cleanup.sh`、`release.sh`、登入提示，以及 `finalize.sh` 用到的函式。這些測試執行的是真正的安裝函式，測試或腳本寫錯時，可能改到執行它們的機器，所以只能在用完即丟的 container 或測試機上執行，不要在自己的電腦上執行，並限制檔案大小。部分案例依系統而不同，請在 Alpine container 裡以 root 與一般使用者各執行一次：

```
docker run --rm --ulimit fsize=104857600 -v "$PWD:/src:ro" -w /src alpine sh -c 'for t in tests/*-test.sh; do sh "$t" || exit 1; done'
docker run --rm --ulimit fsize=104857600 -u 1000 -v "$PWD:/src:ro" -w /src alpine sh -c 'for t in tests/*-test.sh; do sh "$t" || exit 1; done'
```

再到 Ubuntu 測試機上以 `dash` 執行一次：

```
for t in tests/*-test.sh; do (ulimit -f 204800; dash "$t") || break; done
```

每個測試通過時印出 `<名稱> test: PASS`，失敗的案例各印一行 `FAIL:`。

### 端對端測試

端對端測試在已安裝的 VM 上以 `aps` 執行，會先 build 並推送 `tests/e2e/fixtures/` 的 image，透過 CTFd API 建立 instance，並操作 3000 port 的 web app。測試範圍包括建立、編輯、發佈、重新發佈、build 失敗、登入與 Origin 檢查、備份與匯入預覽，以及拖拉順序會寫到 CTFd 的 `position` 與新人的題目列表。

執行程式會從 `challsmith.env` 讀取 `WEB_ADMIN_USER` 與 `WEB_ADMIN_PASSWORD`。清理測試會刪除所有新人與 web session，所以最後才以獨立的 pytest 執行，其他測試失敗時也照樣執行，之後執行程式會檢查是否還有 `challenge-*` container 與 volume 殘留：

```
tests/e2e/run.sh
```

- 測試程式裡的 pip 會從 `aps` 的 Docker client 設定（`~/.docker/config.json` 的 `proxies` 區段）取得 proxy。如果在那裡設了 proxy，`noProxy` 必須包含 `localhost` 與 `127.0.0.1`，否則測試連 CTFd 的流量會被送到 proxy。
- 測試程式會把一份 `pip_conf` build secret 掛進跑 pip 的 container，產生方式與發佈時相同：沒有設定 `NEXUS_PYPI_URL`（環境變數或 `challsmith.env`）時是空檔案，帳密只會從 `NEXUS_CREDENTIALS` 指定的檔案讀取。

### ops 隔離檢查

`ops` 隔離檢查以 root 執行，遇到下列任一情況就會失敗：

- `ops` 連得到任何服務的 container、有對外 port 的 instance 的 container（防火牆對 `docker0`、`br-*` 與 `chal-*` 的規則涵蓋所有 container 網路，但腳本只檢查有對外 port 的 container）、chall-manager、registry，或是 127.0.0.1:3000 的 web app。
- `aps` 連不到 web app。
- 暫時的 `challenge-isocheck` 網路上的 container 連得到任何平台服務。
- `ops` 連不到 CTFd 與 instance 的對外 port。

暫時的網路使用 `chal-` 開頭的 bridge 名稱，所以 instance 防火牆會套用在它上面。每一項「被擋」的檢查都有一個必須連得到的對照，只有平台的 port 例外，因為它們只開在 127.0.0.1，其他位址上沒有可以連的對照。規則會直接拒絕連線，所以被擋的探測必須在 2 秒內失敗，等到逾時才失敗代表封包被丟棄或卡住，同樣算失敗。檢查項目如下：

- 外網位址的 443 port 被擋。
- bridge 閘道上的 sshd 被擋。
- reverse shell 連得到 VM 在 NAT 位址上由 root 與 `ops` 開的監聽 port。
- 平台的 port（8000、3000、5000）被擋。
- 外部 DNS 不論經由 Docker 內建的 DNS 或直接問 NAT 閘道都查不到，但檢查用的 container 仍查得到同一個網路上的 container 名稱。
- 檢查用網路的網段是 172.16.0.0/12 裡的一個 /24，只有 `install.sh` 設定的位址池會切出 /24。
- `ops` 仍然連不到 `chal-*` container 的 IP（由對外 port 的檢查涵蓋）。
- `ops` 不能在 `[::1]` 的 3000、5000 與 8000 提供服務：檢查會在每個 port 啟動一個 `ops` 的監聽，用 `ss` 確認它在監聽，再要求 root 的連線必須失敗。

綁在 `0.0.0.0` 的 instance 會分別用 127.0.0.1 與 VM IP 檢查，綁在其他位址的就用它自己的位址檢查。每個執行中的題目 instance 也必須只接在 `chal-*` 網路上，而且 Docker 的 `dns` 設定是 `127.0.0.1`、解析器選項是 `timeout:1 attempts:1`。檢查也會計時一次經 C 函式庫解析器的查詢，必須在 2 秒內失敗。

另外還會啟動兩個暫時的一般 container（不是 chall-manager 的 instance），container port 分別是 3000 與 5000，確認 `ops` 經由 VM IP 連得到，而 container IP 仍然連不到。VM 沒有全域 IPv4 位址時，會略過 VM IP 的檢查：

```
sudo tests/ops-isolation.sh
```

## 文件檢查

說明文件有兩種語言，分別在 `docs/en` 與 `docs/zh-TW`，由一支腳本檢查兩邊是否一致，另一支腳本測試這支檢查腳本。兩支都只用 Python 標準函式庫，專案沒有 CI，所以修改說明文件後、commit 之前請手動執行。

`python tests/docs-check.py` 會檢查：

- `docs/en` 與 `docs/zh-TW` 的檔名完全相同。
- 同名的檔案，各層級的標題數量相同。
- `README.md`、`README_ZH-TW.md`、`SECURITY.md` 與兩個 docs 資料夾裡的每個相對連結與圖片，都指向存在的檔案。

它不檢查 `#anchor` 連結，只檢查連結指向的檔案。

通過時印出 `docs check: OK`，否則每個問題印一行，並以結束代碼 1 結束。可以另外指定根目錄：`python tests/docs-check.py [ROOT]`。

`python tests/test_docs_check.py` 會執行檢查腳本本身的單元測試，修改 `tests/docs-check.py` 之後請執行。
