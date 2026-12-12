# 題目 instance 的對外連線限制 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 題目 instance 只能連到 192.168.0.0/16（VMware NAT 網段），連不到 CTFd、web app、外網與外部 DNS，學員在 VM 裡用 nc 就接得到 reverse shell。

**Architecture:** 兩個 scenario 都為每個 instance 建立網路，bridge 介面名稱是 `chal-` 加上 identity 的雜湊。主機上新的 nftables table `inet challsmith_instances` 只比對從 `chal-*` 進來的封包，由 systemd 在 Docker 之前載入，Docker 的 drop-in 確認 table 存在才啟動。ops 防火牆加上回應封包的例外與 `chal-*`，安裝程式另外把 Docker 的位址池移出 192.168.0.0/16。每個容器的上游 DNS 設成 `127.0.0.1`，外部名稱因此查不到。

**Tech Stack:** Go（Pulumi docker provider v5、chall-manager SDK）、nftables、systemd、bash／POSIX sh、Python 3 標準函式庫與 unittest。

**Spec:** `docs/superpowers/specs/2026-12-13-instance-egress-design.md`

**開始條件：** PR #31（nginx-php-mongo）合併後才執行，執行前先把 `feat/instance-egress` rebase 到最新的 `main`。

## Global Constraints

- 放行範圍固定為 IPv4 的 `192.168.0.0/16`，不提供設定。公司 proxy 與 Nexus 在 10.0.0.0/8，所以規則檔是固定內容。
- bridge 介面名稱是 `chal-` 加上 identity 的 SHA-256 十六進位前 10 個字元，共 15 個字元（Linux 介面名稱的上限）。Docker 網路名稱維持 `challenge-<identity>`。
- nftables 的 table 是 `inet challsmith_instances`，規則檔安裝到 `/etc/challsmith/instance-firewall.nft`（repo 裡是 `infra/firewall/instance-firewall.nft`），由 `challsmith-instance-firewall.service`（oneshot、RemainAfterExit）在 `docker.service` 之前載入。檔案比照 ops 防火牆，先宣告再刪除 table，再整個重建。
- 失效時封閉：`challsmith_instances` table 不存在時 Docker 不啟動，重新載入規則不能讓 Docker 重新啟動。
- 拒絕時，TCP 回 reset，其他協定回 `icmpx admin-prohibited`。
- 外部 DNS 分兩條路擋：防火牆拒絕 instance 送出的 port 53（容器直接查詢），scenario 把每個容器的 Docker `dns` 設為 `["127.0.0.1"]`（內建 DNS 的上游查詢由主機送出，防火牆看不到，實測見 spec）。
- ops 防火牆在 `docker0`、`br-*` 的拒絕規則之前加上 `meta skuid "ops" ct state established,related accept`，拒絕清單加上 `chal-*`。
- Docker 的 `default-address-pools` 設為 `[{"base": "172.16.0.0/12", "size": 24}]`，`daemon.json` 的其他設定原樣保留，內容有變才重新啟動 Docker。
- build（`docker0`）與平台的 compose 網路不受影響。
- 不做：個別題目的例外、可設定的放行範圍、IPv6 對外連線、記錄被擋的封包、限制 build 的網路。
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式，註解只寫程式看不出的原因。`docker_address_pools.py` 只用標準函式庫（安裝程式直接執行它）。
- 文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`，zh-TW 用台灣用語。
- 測試只用假資料，公開 repo 不能出現 VM 的真實 IP 或帳密。commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`（`<scratchpad>` 由 controller 提供完整路徑），實作者不用 sudo，只有 controller 執行 `install.sh`、e2e、`tests/ops-isolation.sh` 與重新開機。

## Review Focus

- 玩家連 instance：經 127.0.0.1（Docker 的 userland proxy）與 VM 位址連進來的連線都要照常，instance 的回應封包不能被擋（Task 4 的對外 port 檢查、Task 6 的 e2e）。
- 多容器題目的內部連線（nginx 連 php、php 連 db）與服務名稱解析照常（Task 4 的同網路對照、Task 6 的 e2e）。
- 已經有 `daemon.json`（例如 `userland-proxy` 或 log 設定）時，其他設定原樣保留，第二次安裝不改檔、不重新啟動 Docker（Task 2 的測試）。
- 規則沒載入時 Docker 不啟動，重新載入規則時 Docker 不重新啟動（Task 6 的失效封閉步驟）。
- 外部 DNS 查詢要立刻失敗，不能讓容器或 PHP 的請求卡到逾時（Task 1 的 `dns` 斷言、Task 4 的時間上限檢查）。

---

### Task 1: scenario 為每個 instance 建立固定名稱的網路

**Files:**
- Create: `infra/scenarios/internal/scenario/instance_network.go`
- Test: `infra/scenarios/internal/scenario/instance_network_test.go`
- Modify: `infra/scenarios/multi/main.go`、`infra/scenarios/multi/main_test.go`
- Modify: `infra/scenarios/single/main.go`、`infra/scenarios/single/main_test.go`

**Interfaces:**
- Produces:
  - `scenario.BridgeName(identity string) string`
  - `scenario.NewInstanceNetwork(ctx *pulumi.Context, identity string, opts ...pulumi.ResourceOption) (*docker.Network, error)`：Pulumi 資源名稱 `network`（沿用 multi 現在的名稱），Docker 名稱 `challenge-<identity>`，`Internal` 為 false，`Options` 帶 `com.docker.network.bridge.name: BridgeName(identity)`，並加上 `pulumi.DeleteBeforeReplace(true)`，因為網路名稱固定，先建後刪會撞名。
  - 兩個 scenario 的每個容器都加上 `pulumi.DeleteBeforeReplace(true)`：容器名稱固定，取代時只能先刪後建。掛載用的 `ReplaceOnChanges` 照舊。
  - `scenario.ContainerDNS() pulumi.StringArray`：回傳 `["127.0.0.1"]`，兩個 scenario 的每個容器都以它設定 `Dns`。註解寫出原因：Docker 內建 DNS 在主機上問這個位址，那裡沒有服務，外部名稱立刻查不到，服務名稱照常解析。

- [ ] **Step 1: 寫會失敗的測試**

`instance_network_test.go`：

```go
func TestBridgeName(t *testing.T) {
	assert.Equal(t, "chal-9f9f5111f7", BridgeName("0123456789abcdef"))
	assert.Equal(t, "chal-3465f6e697", BridgeName("fedcba9876543210"))
	assert.Len(t, BridgeName(strings.Repeat("x", 200)), 15)
}
```

`multi/main_test.go` 的 `TestMultiOneNetworkAllAttached` 加上：

```go
assert.Equal(t, "chal-9f9f5111f7", nets[0].in["options"].ObjectValue()["com.docker.network.bridge.name"].StringValue())
assert.True(t, nets[0].deleteBeforeReplace)
for _, c := range cs {
	assert.True(t, c.deleteBeforeReplace, c.name)
	assert.Equal(t, []string{"127.0.0.1"}, dnsOf(c), c.name)
}
```

兩個測試檔都加上 `dnsOf(r rec) []string`，寫法同 multi 現有的 `envs`，讀 `r.in["dns"]`。

`single/main_test.go`：比照 multi，讓 `rec` 記下資源名稱與 `deleteBeforeReplace`（取自 `a.RegisterRPC`），新增：

```go
func TestSingleOwnNetwork(t *testing.T) {
	m, _, _, err := run(t, base())
	require.NoError(t, err)
	nets := networks(m) // docker:index/network:Network
	require.Len(t, nets, 1)
	assert.Equal(t, "challenge-"+identity, nets[0].in["name"].StringValue())
	assert.Equal(t, "chal-9f9f5111f7", nets[0].in["options"].ObjectValue()["com.docker.network.bridge.name"].StringValue())
	assert.True(t, nets[0].deleteBeforeReplace)
	c := containers(m)[0]
	attached := c.in["networksAdvanced"].ArrayValue()
	require.Len(t, attached, 1)
	assert.Equal(t, "challenge-"+identity, attached[0].ObjectValue()["name"].StringValue())
	assert.True(t, c.deleteBeforeReplace)
	assert.Equal(t, []string{"127.0.0.1"}, dnsOf(c))
}
```

- [ ] **Step 2: 確認測試失敗**

Run: `sh <scratchpad>/vmtest.sh go`
Expected: FAIL，`BridgeName`、`networks` 與 `dnsOf` 未定義，或 options、`deleteBeforeReplace` 與 `dns` 的斷言失敗。

- [ ] **Step 3: 實作**

`instance_network.go` 放 `BridgeName`、`NewInstanceNetwork` 與 `ContainerDNS`，註解寫出 15 個字元的上限、先刪後建與 DNS 設定的原因。multi 改用 `NewInstanceNetwork`，每個容器的選項都加上先刪後建，`Dns` 設為 `ContainerDNS()`。single 改用 `NewInstanceNetwork`，容器以 `NetworksAdvanced` 接到 `net.Name`，不再用 Docker 預設的 bridge，`Dns` 設為 `ContainerDNS()`，對外的 port 照舊。

- [ ] **Step 4: 確認測試通過**

Run: `sh <scratchpad>/vmtest.sh go`
Expected: 三個 package 都是 `ok`。

- [ ] **Step 5: Commit**

```bash
git add infra/scenarios
git commit -m "feat(scenarios): every instance gets its own network with a chal- bridge name"
```

### Task 2: Docker 的位址池避開 192.168.0.0/16

**Files:**
- Create: `infra/firewall/docker_address_pools.py`
- Test: `tests/test_docker_address_pools.py`
- Modify: `install.sh`（第 4 段，Docker daemon 設定）

**Interfaces:**
- Produces:
  - `POOLS = [{"base": "172.16.0.0/12", "size": 24}]`
  - `with_address_pools(config: dict) -> dict`：回傳設定好 `default-address-pools` 的新 dict，其他鍵原樣保留。
  - `update(path: pathlib.Path) -> bool`：檔案不存在時當成 `{}`，內容有變才寫入（先寫同目錄的暫存檔再 `os.replace`，權限 0644，JSON 縮排 2 格並以換行結尾），有寫入時回傳 True。
  - 指令：`python3 docker_address_pools.py /etc/docker/daemon.json`，印出 `changed` 或 `unchanged`。檔案不是合法 JSON 時，在 stderr 說明並以 2 結束，檔案不動。

- [ ] **Step 1: 寫會失敗的測試**

比照 `tests/test_docs_check.py` 用 unittest，以檔案路徑載入模組（`importlib.util.spec_from_file_location`），每個測試在暫存目錄操作：

- `test_missing_file_is_created_with_the_pools`：`update` 回傳 True，檔案內容是 `{"default-address-pools": POOLS}`。
- `test_other_settings_are_kept`：原本有 `{"userland-proxy": true, "log-driver": "journald"}`，更新後兩個鍵都在，且多了 pools。
- `test_second_run_changes_nothing`：第二次 `update` 回傳 False，檔案位元組與第一次之後相同。
- `test_other_pools_are_replaced`：原本的 pools 是 `[{"base": "192.168.0.0/16", "size": 20}]`，更新後等於 `POOLS`。
- `test_invalid_json_is_left_alone`：檔案內容 `{not json`，以子程序執行指令，結束碼是 2，檔案內容不變。
- `test_command_prints_changed_then_unchanged`：同一個檔案執行兩次指令，依序印出 `changed`、`unchanged`。

- [ ] **Step 2: 確認測試失敗**

Run: `python -m unittest tests/test_docker_address_pools.py -v`
Expected: FAIL，找不到 `infra/firewall/docker_address_pools.py`。

- [ ] **Step 3: 實作模組與安裝程式**

模組照 Interfaces 寫。`install.sh` 第 4 段在 proxy drop-in 之後、`systemctl enable --now docker` 之前執行這個指令：輸出是 `changed` 時把 `changed` 設為 1（沿用該段「有變才重新啟動 Docker」的寫法），指令失敗時停止安裝並保留它的訊息。註解寫出原因：Docker 用完 172.17 到 172.31 後會從 192.168.0.0/16 切網段，instance 網路就會落進放行範圍。

- [ ] **Step 4: 確認測試通過**

Run: `python -m unittest tests/test_docker_address_pools.py -v` 與 `bash -n install.sh`
Expected: 6 個測試通過，語法檢查沒有輸出。

- [ ] **Step 5: Commit**

```bash
git add infra/firewall/docker_address_pools.py tests/test_docker_address_pools.py install.sh
git commit -m "feat(install): Docker address pools stay outside 192.168.0.0/16"
```

### Task 3: instance 防火牆、ops 防火牆的調整與安裝

**Files:**
- Create: `infra/firewall/instance-firewall.nft`
- Create: `infra/firewall/challsmith-instance-firewall.service`
- Create: `infra/firewall/docker-instance-firewall.conf`（安裝成 `/etc/systemd/system/docker.service.d/challsmith-instance-firewall.conf`）
- Modify: `infra/firewall/ops-firewall.nft`、`install.sh`、`uninstall.sh`

**Interfaces:**
- Consumes: Task 1 的 bridge 名稱前綴 `chal-`。
- Produces: table `inet challsmith_instances`、unit `challsmith-instance-firewall.service`，Task 4 與 Task 6 檢查它們。

- [ ] **Step 1: 寫規則檔**

`infra/firewall/instance-firewall.nft` 的規則照 spec 的順序，內容如下。開頭的說明註解由實作者補上，寫出放行範圍與原因：

```nft
table inet challsmith_instances
delete table inet challsmith_instances

table inet challsmith_instances {
  chain forward {
    type filter hook forward priority -10; policy accept;
    iifname "chal-*" ct state established,related accept
    iifname "chal-*" oifname "chal-*" accept
    iifname "chal-*" meta l4proto tcp th dport 53 reject with tcp reset
    iifname "chal-*" udp dport 53 reject with icmpx admin-prohibited
    iifname "chal-*" oifname "docker0" reject with icmpx admin-prohibited
    iifname "chal-*" oifname "br-*" reject with icmpx admin-prohibited
    iifname "chal-*" ip daddr 192.168.0.0/16 accept
    iifname "chal-*" meta l4proto tcp reject with tcp reset
    iifname "chal-*" reject with icmpx admin-prohibited
  }
  chain input {
    type filter hook input priority -10; policy accept;
    iifname "chal-*" ct state established,related accept
    iifname "chal-*" udp dport 53 reject with icmpx admin-prohibited
    iifname "chal-*" tcp dport { 53, 3000, 5000, 8000 } reject with tcp reset
    iifname "chal-*" ip daddr 192.168.0.0/16 accept
    iifname "chal-*" meta l4proto tcp reject with tcp reset
    iifname "chal-*" reject with icmpx admin-prohibited
  }
}
```

- [ ] **Step 2: 寫 unit 與 Docker 的 drop-in**

`challsmith-instance-firewall.service`：`Description`、`After=network.target nftables.service`、`Before=docker.service`，`Type=oneshot`、`RemainAfterExit=yes`、`ExecStart=/usr/sbin/nft -f /etc/challsmith/instance-firewall.nft`，`WantedBy=multi-user.target`。

`docker-instance-firewall.conf`：

```ini
[Unit]
Wants=challsmith-instance-firewall.service
After=challsmith-instance-firewall.service

[Service]
# fail closed: Docker, and so any instance, starts only while the instance rules are loaded
ExecStartPre=/bin/sh -c 'nft list table inet challsmith_instances >/dev/null'
```

用 `Wants=` 而不是 `Requires=`：重新啟動防火牆的 unit 時，Docker 不會跟著重新啟動。

- [ ] **Step 3: 調整 ops 防火牆**

`ops-firewall.nft` 在 `meta skuid "ops" oifname "docker0" reject` 之前加上 `meta skuid "ops" ct state established,related accept`，註解寫出原因：ops 監聽的 nc 要能回應 instance 連進來的 reverse shell，ops 主動發起的連線仍然在後面被擋。在 `br-*` 那一行之後加上 `meta skuid "ops" oifname "chal-*" reject`。

- [ ] **Step 4: 安裝與解除安裝**

`install.sh`：第 4 段在 `systemctl enable --now docker` 與重新啟動 Docker 之前，安裝規則檔、unit 與 drop-in，接著 `systemctl daemon-reload`、`systemctl enable challsmith-instance-firewall.service`、`systemctl restart challsmith-instance-firewall.service`，讓 Docker 啟動前規則就已經載入。第 5b 段照舊安裝 ops 防火牆。

`uninstall.sh`：把 `challsmith-instance-firewall.service` 加進停用並移除 unit 的迴圈，刪掉 drop-in 檔，`daemon-reload` 之後執行 `nft delete table inet challsmith_instances 2>/dev/null || true`。開頭的說明與確認清單加上 instance 防火牆。`daemon.json` 的位址池保留，說明裡要寫出來。

spec 提到「有 instance 執行中時，安裝程式要印出提醒」。這次升級會因位址池重新啟動 Docker，執行中的 instance 一律重設，所以不另外印提醒，改由 Task 5 在 install.md 寫明。

- [ ] **Step 5: 語法檢查**

在 VM 上用一次性的容器檢查兩份規則（需要 `NET_ADMIN`，ops 規則需要 ops 這個使用者）：

```sh
for f in instance-firewall.nft ops-firewall.nft; do
  sh <scratchpad>/vm.sh "docker run --rm -i --cap-add NET_ADMIN alpine:3.24 sh -c 'apk add -q nftables && adduser -D ops && cat > /tmp/rules.nft && nft -c -f /tmp/rules.nft && echo $f OK'" < "infra/firewall/$f"
done
bash -n install.sh && bash -n uninstall.sh
```

Expected: `instance-firewall.nft OK` 與 `ops-firewall.nft OK`，bash 語法檢查沒有輸出。規則的實際效果由 Task 4 的檢查在 Task 6 驗證。

- [ ] **Step 6: Commit**

```bash
git add infra/firewall install.sh uninstall.sh
git commit -m "feat(firewall): instances reach only 192.168.0.0/16, loaded before Docker"
```

### Task 4: 隔離檢查加上 instance 的對外連線

**Files:**
- Modify: `tests/ops-isolation.sh`

**Interfaces:**
- Consumes: Task 1 的 `chal-` 前綴、Task 2 的位址池、Task 3 的 table 與 ops 規則。

- [ ] **Step 1: 改寫檢查**

- `challenge-isocheck` 網路改用 `docker network create -o com.docker.network.bridge.name=chal-isocheck challenge-isocheck`，跟真正的 instance 一樣受防火牆限制。
- 每一項「不通」都要有對照，對照連得到才算數，連不到時印出 `note:` 並跳過該項，不算失敗。新增的檢查：
  1. 外網：主機用 `getent ahostsv4 github.com` 取得第一個位址，Docker 預設 bridge 上的對照容器連得到它的 443，`challenge-isocheck-c` 連不到。
  2. bridge 閘道上的 sshd：root 在主機上連得到 isocheck 網路閘道位址的 22，`challenge-isocheck-c` 連不到。
  3. reverse shell：在 VM 的 NAT 位址（腳本現有的 `hip`）開兩個暫時的監聽 port，一個由 root、一個由 ops 開，`challenge-isocheck-c` 兩個都連得到。腳本結束時把監聽程序收掉。
  4. CTFd、web app 與 registry：`challenge-isocheck-c` 連 `hip` 與閘道位址的 8000、3000、5000 都不通。這三個服務只開在 127.0.0.1，沒有對照可做，註解寫明。
  5. 外部 DNS，兩條路都要測。`challenge-isocheck-c` 比照 scenario 加上 `--dns 127.0.0.1` 啟動：
     - 經內建 DNS 查 `github.com`：Docker 預設 bridge 上的對照容器查得到，`challenge-isocheck-c` 在 5 秒內失敗。用 `timeout 5` 限時，逾時也算失敗。
     - 直接問 NAT 閘道（主機預設路由的閘道位址）：對照容器查得到，`challenge-isocheck-c` 在 5 秒內失敗。
  6. 其他 Docker 網路：沿用現有「instance 網路連不到平台服務」的檢查。
  7. ops 連不到 `chal-*` 網路上容器的 IP：對 `challenge-isocheck-srv` 的 9999 執行現有的 `blocked`。
  8. 位址池：`docker network inspect challenge-isocheck` 的子網不在 192.168.0.0/16。
- 對外 port 的檢查（`check_published_port`）與同網路的對照照舊，確認玩家連得進來、instance 內部連得到。

- [ ] **Step 2: 語法檢查**

Run: `bash -n tests/ops-isolation.sh`
Expected: 沒有輸出。

- [ ] **Step 3: 在舊版上確認會失敗（controller 執行）**

controller 在還沒安裝這個功能的 VM 上以 root 執行。Expected：外網、閘道的 sshd、ops 的監聽 port、外部 DNS 與位址池這幾項 `FAIL`，其他項目照舊 `ok`，最後一行 `ops isolation: FAIL`。

- [ ] **Step 4: Commit**

```bash
git add tests/ops-isolation.sh
git commit -m "test: the isolation check covers instance egress and reverse shells"
```

### Task 5: 文件（中英文）

**Files:**
- Modify: `docs/en/security.md`、`docs/zh-TW/security.md`
- Modify: `docs/en/install.md`、`docs/zh-TW/install.md`
- Modify: `docs/en/authoring.md`、`docs/zh-TW/authoring.md`
- Modify: `docs/en/troubleshooting.md`、`docs/zh-TW/troubleshooting.md`
- Modify: `docs/en/development.md`、`docs/zh-TW/development.md`

- [ ] **Step 1: 改寫**

- security.md：在 ops 防火牆之後新增一節「The instance firewall」，說明放行的範圍（192.168.0.0/16，包含 VM 自己的 NAT 位址、回應玩家的封包與 instance 內部的連線）、擋掉的範圍（外網、10.0.0.0/8 等其他內網，因此公司 proxy 與 Nexus 也在內、經 bridge 閘道連主機、CTFd、web app、registry、其他 Docker 網路、外部 DNS、IPv6）、失效時封閉，以及 Docker 位址池。ops 防火牆一節補上 `chal-*` 與回應連線的例外，並說明學員在 VM 裡接 reverse shell 的方式。nginx-php-mongo 分支寫的「題目容器連得到 VM 能連的任何位址」改成新的說法。
- install.md：升級到這一版時，Docker 會因位址池的設定重新啟動一次，執行中的 instance 會像重新開機時一樣被重設。proxy 一節說明題目容器只能連 192.168.0.0/16，因此連不到 proxy。解除安裝一節加上 instance 防火牆，並說明 `daemon.json` 的位址池會保留。
- authoring.md：題目容器沒有外網與外部 DNS，服務名稱照常解析，需要下載的東西放在 build。reverse shell 要連到 VM 在 NAT 網段的位址（`ip addr` 看得到的 192.168.x.y），或學員電腦在 NAT 網段的位址。
- troubleshooting.md：Docker 起不來時，檢查 `systemctl status challsmith-instance-firewall` 與 `nft list table inet challsmith_instances`。題目需要外網時，說明這是設計上的限制。
- development.md：「The ops isolation check」一節列出新增的檢查。

- [ ] **Step 2: 檢查**

Run: `python tests/docs-check.py`，以及對每個改到的 zh-TW 檔案執行 `python <zh-tw-writing>/scripts/check_zh.py <file>`（controller 提供腳本路徑）。
Expected: `docs check: OK`，改到的段落沒有新的用語、標點或 AI 腔提醒。

- [ ] **Step 3: Commit**

```bash
git add docs/en docs/zh-TW
git commit -m "docs: the instance firewall, reverse shells and the Docker address pools"
```

### Task 6: VM 驗收（controller 執行）

- [ ] 原地升級，確認沒有重新產生密碼，Docker 因位址池重新啟動一次，`docker info` 的 `DefaultAddressPools` 是 172.16.0.0/12 切成 /24，`challsmith-instance-firewall.service` 是 active，`nft list table inet challsmith_instances` 列得出規則。
- [ ] 以 root 執行 `tests/ops-isolation.sh`：全部 `ok`，最後一行 `ops isolation: PASS`。
- [ ] 完整 e2e：等候上限跑之前暫時改成 30，跑完改回使用者設定的 0。新 instance 的 bridge 是 `chal-` 開頭，子網在 172.16.0.0/12。
- [ ] reverse shell 實測：從一個真正 instance 的容器連到 ops 在 VM NAT 位址上開的 nc，能雙向傳文字。
- [ ] 外部 DNS 實測：在真正 instance 的容器裡查 `github.com` 立刻失敗，查同一個 instance 的服務名稱照常成功。
- [ ] 失效時封閉：刪掉 table 後重新啟動 Docker 會失敗；重新啟動防火牆的 unit 後，Docker 啟動成功；Docker 執行中重新啟動防火牆的 unit，Docker 的 PID 不變。
- [ ] 重新開機（先問使用者）：開機後 unit 是 active、Docker 正常，instance 照開機時的行為重設。
- [ ] 解除安裝再重裝（先問使用者，不加 `--volumes`）：解除安裝後 table、unit 與 drop-in 都不在了，重裝後一切照常，題目資料還在。

### Task 7: 資安檢查（controller 執行）

- [ ] 在最終審查與修正之後、開 PR 之前，做資安檢查。範圍照 spec：這份規則（forward 與 input 鏈、DNS、ops 的例外）、bridge 介面名稱的產生方式、失效時封閉的行為，以及 Docker 位址池的設定。
- [ ] 發現的問題各自先寫出重現的測試，再修正，最後重跑受影響的檢查。
