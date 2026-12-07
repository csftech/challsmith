# 題目監聽位址與 VM IP 顯示 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** instance 的對外 port 預設綁在 `0.0.0.0`，出題者可在 web app 的設定頁修改，CTFd 顯示 VM 網卡的 IP，讓學員從另一台 Kali VM 連進題目。

**Architecture:** 主機目錄 `/etc/challsmith/net/` 放兩個檔案：`listen` 由 api 依設定頁寫入，`host-ip` 由開機腳本偵測後寫入。chall-manager 唯讀掛載這個目錄，scenario 建立 instance 時讀取兩者，決定 port 綁定的位址與 CTFd 顯示的主機名稱。ops 防火牆擋 3000、5000 的規則改為比對撥出的 port，讓 container port 是 3000、5000 的題目也能從 VM IP 開啟。

**Tech Stack:** Go 1.27／pulumi-docker v5.3.0（mock 測試）、Python 3／FastAPI／Pydantic 2、Next.js 16／next-intl、POSIX sh、nftables、pytest。

**Spec:** `docs/superpowers/specs/2026-12-07-listen-address-design.md`（執行後的修正見 spec 的「實作後的修正」：佔位字樣改為 `VM-IP`、只有 `127.0.0.1` 顯示 `localhost`、設定頁的 IP 警告）

## Global Constraints

- 主機目錄 `/etc/challsmith/net/`，目錄 755、檔案 644，檔名固定為 `listen` 與 `host-ip`，內容是一行 IPv4 位址加換行。兩邊都以「同目錄寫暫存檔、設權限、rename」更新。
- 主機與 container 用同一個路徑：chall-manager `/etc/challsmith/net:/etc/challsmith/net:ro`，api `/etc/challsmith/net:/etc/challsmith/net`（可寫）。Go 常數 `scenario.NetworkDir = "/etc/challsmith/net"`，api 設定 `network_dir`（環境變數 `NETWORK_DIR`，預設 `/etc/challsmith/net`）。
- 只支援 IPv4，拒絕 IPv6、IPv4-mapped IPv6、前導零（`010.0.0.1`）與任何其他字串。`listen` 不存在或空白時視為 `0.0.0.0`。
- 顯示的主機名稱：監聽位址是 loopback（`127.0.0.0/8`）時為 `localhost`；是 `0.0.0.0` 時為 `host-ip` 的內容，檔案不存在、內容不是 IPv4、或內容是 loopback／`0.0.0.0` 時為 `<VM IP>`；其他情況為監聽位址本身。Go、後端（`host_ip` 欄位）與前端預覽用同一套規則。
- API：`GET /settings/network` 回 `{"listen": str, "host_ip": str | null}`；`PUT /settings/network` 收 `{"listen": str}`，錯誤時回 400、`code` 為 `invalid_listen`。
- 防火牆規則全文：`meta skuid "ops" oifname "lo" meta l4proto tcp ct original proto-dst { 3000, 5000 } reject with tcp reset`，取代原本的 `tcp dport { 3000, 5000 }` 那一行，其他規則不動。
- CTFd、web app、registry 仍只綁 `127.0.0.1`。不新增 systemd unit。不新增相依套件。
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式（條件運算式選函式再呼叫、把副作用藏在 comprehension、一行多個無關指派、巢狀三元運算）。註解只寫程式看不出的原因。
- 分層為 routes → services，模組以帶後綴的名稱匯入，不用 `as`。前端文字走 next-intl，兩個語系的鍵一致，zh-TW 用台灣用語，介面上寫「instance」。訊息裡的 `<VM IP>` 一律以變數帶入，因為 next-intl 會把 `<...>` 當成標籤。
- 測試只用假資料（例如 `192.168.56.20`）。commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，新的 shell 腳本在 git 裡設為 100755（`git update-index --chmod=+x`），不 push。
- 測試都在 dev VM 上以 aps 執行：Go `docker run --rm -v "$PWD/infra/scenarios:/src" -w /src golang:1.27-alpine go test ./...`，後端 `sh backend/tests/run.sh`，前端 `docker build frontend`（含型別檢查、node 測試、next build）。

## Review Focus

- `listen` 被手動改成亂碼或 IPv6：scenario 回傳含檔案路徑與 `listen` 字樣的錯誤，不建立任何 container；設定頁仍顯示原始內容，讓出題者能改回來（Task 1、Task 2 的測試）。
- 開機時沒偵測到 IP，或 `host-ip` 內容是垃圾：instance 照常建立，CTFd 顯示 `<VM IP>`（Task 1、Task 4 的測試）。
- scenario 讀檔時 api 正在寫入：寫入是同目錄 rename，不會讀到半個檔案，目錄裡也不留暫存檔（Task 2 的測試）。
- 前後空白與前導零：` 127.0.0.1 ` 正規化為 `127.0.0.1`，`010.0.0.1` 在前後端都被拒絕（Task 2、Task 3 的測試）。
- container port 是 3000 或 5000 的題目：`ops` 從 VM 連 `<VM IP>:<port>` 是通的，連 registry 與 web app 仍被擋（Task 5 的 ops 隔離檢查）。

---

### Task 1: scenario 讀取監聽位址與 VM IP

**Files:**
- Create: `infra/scenarios/internal/scenario/network.go`、`infra/scenarios/internal/scenario/network_test.go`
- Modify: `infra/scenarios/internal/scenario/conninfo.go`、`conninfo_test.go`
- Modify: `infra/scenarios/single/main.go`、`single/main_test.go`、`infra/scenarios/multi/main.go`、`multi/main_test.go`

**Interfaces:**
- Produces（Go，package `scenario`）：

```go
const NetworkDir = "/etc/challsmith/net"

// Network says where the entry port listens and which host the connection info shows.
type Network struct {
	Listen string // IPv4 address the published port binds to, e.g. "0.0.0.0"
	Host   string // "localhost", the VM IP, the listen address, or "<VM IP>"
}

func ReadNetwork(dir string) (Network, error)
func ConnectionInfo(protocol, host string, hostPort int) string
```

- single 與 multi 各加一個 package 變數 `var networkDir = scenario.NetworkDir`，`deploy` 一開始呼叫 `scenario.ReadNetwork(networkDir)`，錯誤直接回傳。multi 裡已經有叫 `net` 的變數，Network 的變數取別的名字。

- [ ] **Step 1: 寫 `ReadNetwork` 的表格測試** `TestReadNetwork`，每列在 `t.TempDir()` 寫入指定檔案：

| 檔案 | Listen | Host |
|---|---|---|
| 沒有檔案 | `0.0.0.0` | `<VM IP>` |
| `listen: "\n"`、`host-ip: "192.168.56.20\n"` | `0.0.0.0` | `192.168.56.20` |
| `listen: "127.0.0.1\n"` | `127.0.0.1` | `localhost` |
| `listen: "127.1.2.3"` | `127.1.2.3` | `localhost` |
| `listen: " 192.168.56.20 "`、`host-ip: "10.0.0.5"` | `192.168.56.20` | `192.168.56.20` |
| `listen: "0.0.0.0"`、`host-ip: "not-an-ip"` | `0.0.0.0` | `<VM IP>` |
| `listen: "0.0.0.0"`、`host-ip: "127.0.0.1"` | `0.0.0.0` | `<VM IP>` |

另寫 `TestReadNetworkRejectsNonIPv4`：`listen` 為 `::`、`::ffff:10.0.0.1`、`010.0.0.1`、`abc` 時回傳錯誤，錯誤字串含 `listen`。

- [ ] **Step 2: 更新 `TestConnectionInfo`**：`ConnectionInfo("http", "192.168.56.20", 32768) == "http://192.168.56.20:32768"`、`ConnectionInfo("tcp", "192.168.56.20", 32768) == "nc 192.168.56.20 32768"`、`ConnectionInfo("http", "localhost", 32768) == "http://localhost:32768"`。

- [ ] **Step 3: 更新 single 與 multi 的測試**：兩個 `main_test.go` 各加 `TestMain`，把 `networkDir` 指到一個空的暫存目錄，讓測試不會讀到真的 `/etc` 路徑；加一個 helper `useNetwork(t, files map[string]string)`，建立寫好檔案的 `t.TempDir()` 並設定 `networkDir`，用 `t.Cleanup` 還原。
  - 預設（空目錄）時 entry port 的 `ip` 是 `0.0.0.0`（取代原本斷言的 `127.0.0.1`）。
  - `useNetwork(t, {"host-ip": "192.168.56.20"})` 時，連線資訊為 `http://192.168.56.20:32768`，tcp 為 `nc 192.168.56.20 32768`。
  - 新增 `TestSingleListenLoopback`／`TestMultiListenLoopback`：`{"listen": "127.0.0.1"}` 時 `ip` 是 `127.0.0.1`，連線資訊是 `http://localhost:32768`。
  - 新增 `TestSingleBadListenFails`／`TestMultiBadListenFails`：`{"listen": "::1"}` 時 `deploy` 回傳含 `listen` 的錯誤，而且沒有建立任何 container 資源。
  - multi 的非 entry 服務仍然沒有 `ports`。

- [ ] **Step 4: 跑測試確認失敗**（`ReadNetwork` 未定義、斷言不符）。

- [ ] **Step 5: 實作 `network.go`**：讀到的內容先 `strings.TrimSpace`，再用 `netip.ParseAddr` 加 `Is4()` 判斷 IPv4（它本身就拒絕前導零與 IPv4-mapped），讀檔時 `fs.ErrNotExist` 視為空白，其他讀取錯誤回傳。`host-ip` 只用來顯示，任何讀取或解析問題都退回 `<VM IP>`。錯誤訊息格式為 `listen address %q in %s is not an IPv4 address`（第二個參數是檔案路徑）。

- [ ] **Step 6: 改 `conninfo.go`、single 與 multi**：`ConnectionInfo` 加 `host` 參數；兩個 scenario 的 `Ip` 改用 `Network.Listen`，`ConnectionInfo` 傳 `Network.Host`。

- [ ] **Step 7: 跑 Go 測試全部通過**，`gofmt -l .` 沒有輸出。

- [ ] **Step 8: Commit** `feat(scenarios): bind the entry port to the configured listen address`

### Task 2: api 的網路設定

**Files:**
- Modify: `backend/app/core/config.py`（`network_dir`）、`backend/app/main.py`（註冊 router）、`backend/app/services/errors.py`（docstring 加 `network: invalid_listen`）
- Create: `backend/app/schemas/network_schema.py`、`backend/app/services/network_service.py`、`backend/app/api/routes/network.py`
- Test: `backend/tests/test_network.py`

**Interfaces:**
- Produces：

```python
# network_schema.py
class NetworkBody(BaseModel):
    listen: str

# network_service.py
DEFAULT_LISTEN = "0.0.0.0"
def get_network() -> dict      # {"listen": str, "host_ip": str | None}
def put_network(listen: str) -> dict   # same shape as get_network(); BadRequest(code="invalid_listen")
```

- routes：`GET /settings/network`、`PUT /settings/network`，與其他 router 一樣掛 `require_session`。

- [ ] **Step 1: 寫測試** `backend/tests/test_network.py`。fixture 以 `dataclasses.replace(network_service.get_settings(), network_dir=str(tmp_path))` 搭配 monkeypatch 改目錄（同 `test_cleanup.py` 的寫法），登入的 client 比照 `test_challenges.py` 的 `api` fixture。
  - `test_network_defaults`：空目錄時 GET 回 `{"listen": "0.0.0.0", "host_ip": None}`。
  - `test_network_host_ip`：`host-ip` 為 `"192.168.56.20\n"` 時 `host_ip == "192.168.56.20"`；為 `"garbage"`、`"127.0.0.1"`、`"0.0.0.0"` 時為 `None`。
  - `test_put_network_normalizes_and_writes`：PUT `" 127.0.0.1 "` 回 200、`listen == "127.0.0.1"`；檔案內容 `"127.0.0.1\n"`、權限 `0o644`；目錄裡只有 `listen`，沒有暫存檔。
  - `test_put_network_rejects`：`"::"`、`"::ffff:10.0.0.1"`、`"010.0.0.1"`、`"256.0.0.1"`、`""`、`"0.0.0.0/0"`、`"abc"` 都回 400、`code == "invalid_listen"`，而且不建立 `listen`。
  - `test_get_shows_hand_edited_listen`：`listen` 檔為 `"bogus\n"` 時 GET 的 `listen == "bogus"`。
  - `test_network_requires_session`：沒登入的 GET 回 401。

- [ ] **Step 2: 跑測試確認失敗。**

- [ ] **Step 3: 實作。** `put_network` 先 strip，再以 `ipaddress.IPv4Address` 驗證並正規化，錯誤訊息 `listen address {listen!r} must be an IPv4 address, e.g. 0.0.0.0`；寫檔用同目錄的 `tempfile.mkstemp`、`os.chmod(0o644)`、`os.replace`。`get_network` 的 `listen` 回傳 strip 後的原始內容（空白或不存在時為 `DEFAULT_LISTEN`），不驗證，讓設定頁看得到手改的錯誤值。

- [ ] **Step 4: 跑後端全部測試通過。**

- [ ] **Step 5: Commit** `feat(api): read and write the instance listen address`

### Task 3: 設定頁

**Files:**
- Create: `frontend/app/api/settings/network/route.ts`（GET 與 PUT，寫法同 `frontend/app/api/settings/git/route.ts`，只換路徑）
- Create: `frontend/lib/network.ts`、`frontend/lib/network.test.ts`、`frontend/app/settings/page.tsx`
- Modify: `frontend/components/shell.tsx`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes：Task 2 的 API（經 BFF 為 `/api/settings/network`）。
- Produces：

```ts
export const UNKNOWN_HOST = "<VM IP>";
export function isIPv4(s: string): boolean;   // four decimal parts 0-255, no leading zeros, nothing else
export function previewHost(listen: string, hostIp: string | null): string | null;  // null: not an IPv4
```

- [ ] **Step 1: 寫 `network.test.ts`**：`previewHost("", "192.168.56.20") === "192.168.56.20"`、`previewHost("0.0.0.0", null) === "<VM IP>"`、`previewHost("127.0.0.1", "192.168.56.20") === "localhost"`、`previewHost("127.1.2.3", null) === "localhost"`、`previewHost(" 10.0.0.5 ", null) === "10.0.0.5"`；`"010.0.0.1"`、`"::1"`、`"1.2.3"`、`"256.1.1.1"`、`"1.2.3.4.5"` 都回 `null`。

- [ ] **Step 2: 跑 node 測試確認失敗，實作 `network.ts`，再跑到通過。**

- [ ] **Step 3: 設定頁** `/settings`，`Shell` 標題用 `nav.settings`，一個 `panel`「題目連線」，結構比照 `frontend/app/sync/page.tsx` 的 Git 設定區塊：
  - 載入時 GET，輸入框綁定 `listen`，下方三行說明。
  - 顯示偵測到的 VM IP，沒有時顯示 `hostIpNone`。
  - 「CTFd 會顯示」的網址由 `previewHost` 即時算出，格式 `http://<host>:<port>`（整串以變數 `{url}` 帶入訊息），`previewHost` 回 `null` 時不顯示這一行。
  - 儲存時 PUT，成功顯示 `saved`（`note-ok`），失敗用 `useErrorText` 顯示（`error`）。
- [ ] **Step 4: 導覽列**：`shell.tsx` 在「系統」群組的「發佈前清理」之後加 `item("/settings", "<新圖示>", t("settings"))`，圖示是與其他圖示同風格的 24×24 stroke 圖（例如滑桿）。

- [ ] **Step 5: 訊息**（en 與 zh-TW 鍵相同）。zh-TW 的文字：

| 鍵 | zh-TW |
|---|---|
| `nav.settings` | 設定 |
| `settings.network` | 題目連線 |
| `settings.listen` | 監聽位址 |
| `settings.hintAll` | 0.0.0.0：從其他機器（例如 Kali）也連得到 |
| `settings.hintLocal` | 127.0.0.1：只有這台 VM 連得到 |
| `settings.hintIp` | 也可以填這台 VM 的某個 IP |
| `settings.hostIp` | 偵測到的 VM IP：{ip} |
| `settings.hostIpNone` | 沒有偵測到 VM IP，CTFd 會顯示 {unknown}，請學員自行代換成這台 VM 的 IP |
| `settings.preview` | CTFd 會顯示：{url} |
| `settings.save` | 儲存 |
| `settings.saved` | 已儲存。執行中的 instance 維持原本的位址，學員重新啟動 instance 後才會套用。 |
| `errors.invalid_listen` | 監聽位址必須是 IPv4 位址，例如 0.0.0.0。 |

en 用對應的英文，`{unknown}` 帶入 `UNKNOWN_HOST`。

- [ ] **Step 6: `docker build frontend` 通過**（型別檢查、node 測試、next build）。

- [ ] **Step 7: Commit** `feat(web): settings page for the instance listen address`

### Task 4: 主機端：IP 偵測、掛載與防火牆

**Files:**
- Create: `infra/boot/host-ip.sh`、`tests/host-ip-test.sh`（兩者 100755）
- Modify: `infra/boot/challsmith-boot-reset.service`、`install.sh`（5c 段）、`infra/compose.yaml`（chall-manager 與 api 的 volumes）、`infra/firewall/ops-firewall.nft`

**Interfaces:**
- Produces：`host-ip.sh` 讀兩個環境變數，`HOST_IP_DIR`（預設 `/etc/challsmith/net`）與 `HOST_IP_WAIT`（秒，預設 30），一律以 0 結束。

- [ ] **Step 1: 寫 `tests/host-ip-test.sh`**（任何使用者都能跑，不需要 root）：在暫存目錄放一個假的 `ip` 指令並放到 `PATH` 最前面，它印出測試指定的 `ip -4 -o addr show scope global` 格式輸出；`HOST_IP_DIR` 指到暫存目錄、`HOST_IP_WAIT=1`。案例：
  - `docker0`、`br-1a2b` 排在 `ens33` 之前：`host-ip` 是 `ens33` 的位址。
  - `ens33` 與 `ens34` 都有：取 `ens33`。
  - 只有 `docker0` 與 `veth9`，且預先放一個內容 `10.9.9.9` 的舊 `host-ip`：檔案被刪除，結束碼 0。
  - 寫入後的 `host-ip` 權限是 644、內容是一行位址。
  全部通過印 `host-ip test: PASS` 並以 0 結束，否則印出失敗的案例並以 1 結束。

- [ ] **Step 2: 跑測試確認失敗，實作 `host-ip.sh`，再跑到通過。** 取位址的方式：`ip -4 -o addr show scope global` 的第 2 欄是介面名稱，略過符合 `^(docker0|br-|veth)` 的列，取第一列第 4 欄去掉 `/prefix`。每秒重試，最多 `HOST_IP_WAIT` 秒。找到時在同目錄寫暫存檔、`chmod 644`、`mv -f` 成 `host-ip`，並印出位址；找不到時 `rm -f host-ip` 並在 stderr 說明 CTFd 會顯示 `<VM IP>`。目錄不存在時以 755 建立。

- [ ] **Step 3: 開機執行**：`challsmith-boot-reset.service` 的 `[Service]` 加 `ExecStartPre=-/opt/challsmith/infra/boot/host-ip.sh`，放在 `ExecStart` 之前。

- [ ] **Step 4: install.sh**：在 5c 段 `install -d -m 755 /etc/challsmith/net`，並執行一次 `"$SRC/infra/boot/host-ip.sh"`（在 `dc up` 之前，所以掛載來源已存在）。

- [ ] **Step 5: compose**：chall-manager 的 volumes 加 `- /etc/challsmith/net:/etc/challsmith/net:ro`，api 的 volumes 加 `- /etc/challsmith/net:/etc/challsmith/net`，各附一行說明用途的註解（scenario 讀監聽位址與 VM IP；設定頁寫入監聽位址）。

- [ ] **Step 6: 防火牆**：把 `ops-firewall.nft` 的 `tcp dport { 3000, 5000 }` 那一行換成 Global Constraints 裡的規則全文，並更新上方註解，說明原因：Docker 會在這個 hook 之前把連往本機 IP 的 published port DNAT 成 container 的 port，用 `tcp dport` 會把 container port 是 3000（`node-nextjs`）或 5000（`python-flask`）的 instance 擋掉，所以比對撥出的 port。

- [ ] **Step 7: 檢查**：`bash -n install.sh`、`sh -n infra/boot/host-ip.sh`、在 VM 上 `sudo nft -c -f infra/firewall/ops-firewall.nft` 沒有錯誤、`sh tests/host-ip-test.sh` 通過。

- [ ] **Step 8: Commit** `feat(infra): detect the VM IP at boot and share it with chall-manager`

### Task 5: e2e、ops 隔離檢查與 README

**Files:**
- Modify: `tests/e2e/test_single.py`、`tests/ops-isolation.sh`、`README.md`、`README_ZH-TW.md`

**Interfaces:**
- Consumes：Task 2 的 `GET/PUT {WEB}/api/settings/network`（e2e 以 `web` fixture 呼叫，回應用 `check()` 取 JSON）。

- [ ] **Step 1: e2e**：把 `test_instance_ports_bound_to_localhost_only` 改成 `test_instance_listen_address(admin, register_user, create_challenge, web)`：
  - 先 GET 設定，斷言 `listen == "0.0.0.0"` 且 `host_ip` 不是空的（失敗訊息說明測試假設預設值）。
  - carol 的 instance：連線資訊的 hostname 等於 `host_ip`；該 port 的 IPv4 監聽位址集合是 `{"00000000"}`，沒有 IPv6 監聽。
  - 平台的 8000、5000、3000 仍然只有 `{"0100007F"}`。
  - 在 `try` 裡 PUT `127.0.0.1`，dave 的新 instance：hostname 是 `localhost`，監聽位址集合是 `{"0100007F"}`；`finally` 把設定 PUT 回原本的值。

- [ ] **Step 2: ops 隔離檢查**（`tests/ops-isolation.sh`）：
  - `hip` 的取法改成略過 `docker0`、`br-*`、`veth*`（同 `host-ip.sh`）。
  - 執行中的 instance：`docker port` 顯示 `0.0.0.0:<p>` 時，`ops` 連 `127.0.0.1:<p>` 與 `$hip:<p>` 都要通；`127.0.0.1:<p>` 時照舊；container IP 仍然 `blocked`。
  - 新增一段不需要有執行中 instance 的檢查：在既有的 `challenge-isocheck` 網路上啟動兩個暫時的 container，分別以 `nc` 監聽 3000 與 5000，以 `-p 0.0.0.0::<port>` 發佈；root 連得到 `$hip:<對外 port>` 作為正向對照，`ops` 連 `$hip:<對外 port>` 與 `127.0.0.1:<對外 port>` 都要通，連 container IP 要 `blocked`。這兩個 container 加進 `iso_clean`。
  - 既有的 registry、web app、chall-manager 與網際網路檢查不變。

- [ ] **Step 3: README（英文與中文）**：架構圖的 instance 位址改成 `<VM IP>:<random port>`；「All published ports bind to 127.0.0.1」與安全注意事項改成「平台服務只綁 127.0.0.1，instance 的 port 預設綁 0.0.0.0、同網段可連，可在設定頁改」；`protocol` 表格的 `http://localhost:<port>` 改為 `http://<host>:<port>` 並說明 host 的規則；`entry` 一列的「bound to 127.0.0.1」改為綁在設定的監聽位址；出題流程加一段設定頁說明（預設、三種值、執行中的 instance 要重新啟動才套用、開機偵測 VM IP）；ops 隔離檢查的說明補上 3000／5000 的 instance 與 VM IP；ops 防火牆段落補一句比對撥出 port 的原因。中文版用台灣用語，風格同現有段落。

- [ ] **Step 4: Commit** `test(e2e): check the listen address; docs for the settings page`

### Task 6: VM 驗收與完整資安檢測（controller 執行）

- [ ] **Step 1:** 把分支複製到 VM，`sudo ./install.sh` 就地升級：結束碼 0，沒有重新產生密碼，`/etc/challsmith/net/host-ip` 是 ens33 的位址。
- [ ] **Step 2:** 完整 e2e（`tests/e2e/run.sh`）全部通過，結束後沒有 `challenge-*` container 與 volume。
- [ ] **Step 3:** `sudo tests/ops-isolation.sh` 為 PASS；`sh tests/host-ip-test.sh` 為 PASS。
- [ ] **Step 4:** 從另一台機器（Windows 主機代替 Kali）以 CTFd 顯示的 `http://<VM IP>:<port>` 開啟一個執行中的 instance。
- [ ] **Step 5:** 以 Playwright 檢查設定頁：顯示偵測到的 IP、預覽隨輸入更新、輸入 `010.0.0.1` 時預覽消失且儲存顯示錯誤、儲存 `127.0.0.1` 顯示成功訊息，最後改回 `0.0.0.0`。
- [ ] **Step 6:** `sudo systemctl restart challsmith-boot-reset`：`host-ip` 重新寫入，instance 被清除。
- [ ] **Step 7:** 依使用者的規定，對整個 codebase 做一次完整資安檢測（最強 model、最高 effort），修正發現的問題後再重新做一次完整檢測，直到沒有新的修正。
