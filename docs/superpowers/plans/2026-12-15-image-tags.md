# 浮動的 image tag 與 plugin 下載 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 四個 image 改用跟著上游走的 tag（CTFd 的資料庫例外，留在 `mariadb:11`），下載 Pulumi plugin 時在 `GIT_SSL_NO_VERIFY=true` 的環境略過 TLS 憑證檢查。

**Architecture:** 只有設定、測試資料、一個 shell 函式與文件的變更。有行為差異的是兩處：`nginx-php-db` 範本的資料庫從 MariaDB 11.8 換成 12.3；`install.sh` 的 `fetch_verified` 依現有的 `GIT_SSL_NO_VERIFY` 決定 curl 要不要加 `-k`。

**2026-12-15 的修訂：** 原本 CTFd 的資料庫也要換成 `mariadb:lts`，Task 1 已經照做。之後在 dev VM 上實測，全新的 MariaDB 12.3 資料庫會讓 CTFd 3.8.9 的 migration 失敗（`Can't DROP FOREIGN KEY awards_ibfk_1`：MariaDB 12 把自動產生的外鍵名稱改成 `1`、`2`，CTFd 的 migration 用舊的 `<table>_ibfk_<n>` 名稱刪外鍵），同樣的做法在 `mariadb:11` 上成功。所以新增 Task 3 把 CTFd 的資料庫改回 `mariadb:11`，原本的驗收順延成 Task 4，升級預演與備份不再需要。

**Tech Stack:** Docker、docker compose、MariaDB 官方 image、bash、pytest。

**Spec:** `docs/superpowers/specs/2026-12-15-alpine-server-design.md` 的「第一個 PR：image 調整與 curl」。這是三個 PR 的第一個，另外兩個各有自己的計畫。

## Global Constraints

- tag 的對應固定如下，repo 裡每一處都要換，包含測試資料、介面的範例文字與文件：

  | 原本 | 改成 |
  |---|---|
  | `node:26.13.1-alpine3.24` | `node:26-alpine` |
  | `mariadb:11` | `mariadb:lts` |
  | `alpine:3.24` | `alpine:latest` |
  | `alpine/git:v2.47.2` | `alpine/git:latest` |

- 其他 image 都不動。`docs/superpowers/` 底下的舊文件是歷史紀錄，不改。`authoring.md` 裡的 `csftech/php-ext:8.3.37-fpm-alpine3.24` 是另一個 image 的 tag，不改。
- `infra/compose.yaml` 的 `ctfd-db` 例外，維持 `mariadb:11`（原因見上面的修訂），不加 `MARIADB_AUTO_UPGRADE`。兩份 README 的服務圖也照實寫 `mariadb 11`。範本、測試資料與文件裡當作範例的 image 用 `mariadb:lts`。
- `install.sh` 只改 `fetch_verified`：`GIT_SSL_NO_VERIFY` 剛好是 `true` 時兩行 `curl` 才加 `-k`，其他的值（包含空的與 `1`）照舊驗證憑證。不新增設定項。Burp 的下載不動，腳本維持 bash（改成 sh 是下一個 PR），但新寫的幾行只用 POSIX sh 的語法。
- 文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`。zh-TW 用台灣用語，中英文之間加空格。
- 程式與腳本的寫法以人為本，註解只寫看不出來的原因。
- 測試只用假資料。公開 repo 不能出現 VM 的真實 IP 或帳密，寫下來時一律用 192.168.x.y。不讀取也不印出 `.env`、`challsmith.env`、`nexus.credentials`。
- commit 訊息用英文 conventional 格式，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。push、PR、合併都要使用者明確同意。
- 測試在 dev VM 上跑：`sh <scratchpad>/vmtest.sh backend|frontend|smoke`（後端可以接一個測試檔或一個 `-k` 字，參數不加引號）。VM 只能透過 scratchpad 的 `vm.sh` 與 `vmtest.sh`。

## Review Focus

- compose 設定的資料庫 image 配上全新的資料庫：CTFd 要能建表、跑完 plugin 的 migration 並完成初始設定（Task 4 Step 2，資料庫 image 從分支的 `infra/compose.yaml` 讀出來）。
- 既有安裝就地升級：CTFd 的資料庫不換版本，資料要原封不動（Task 4 Step 3 安裝前後的快照）。
- 會重新簽發 TLS 憑證的 proxy：設了 `GIT_SSL_NO_VERIFY=true` 時 plugin 與 checksum 檔都下載得到；沒設，或值不是剛好 `true` 時，仍然因為憑證不被信任而失敗（Task 4 Step 1 的四種情況）。
- `nginx-php-db` 範本換成 `mariadb:lts`、`tcp` 範本與兩支測試腳本換成 `alpine:latest`：instance 要能 healthy，測試腳本依賴的 busybox `nc` 參數要還能用（Task 4 的 smoke、e2e 與 ops 隔離檢查）。
- 換 tag 之後的發佈前清理：`mariadb:11`（CTFd 的資料庫在用）與 `mariadb:lts`（範本的基底）都要留著，`alpine:3.24` 不再被保留（Task 4 在 e2e 的清理之後檢查 image 清單）。

---

### Task 1: image tag

**Files:**
- Modify: `backend/templates/nginx-php-db/db/Dockerfile`、`backend/templates/tcp/app/Dockerfile`、`infra/compose.yaml`、`frontend/Dockerfile`、`infra/ctfd/Dockerfile`
- Modify: `backend/app/services/image_cleanup_service.py:71`（docstring 的範例）、`frontend/messages/en.json:246`、`frontend/messages/zh-TW.json:246`
- Modify: `tests/ops-isolation.sh:135`、`tests/templates-smoke.sh:78`、`tests/e2e/test_multi.py:11`
- Modify: `README.md:37`、`README_ZH-TW.md:37`、`docs/en/` 與 `docs/zh-TW/` 的 `authoring.md`、`reference.md`、`release.md`、`install.md`
- Test: `backend/tests/test_image_cleanup.py`、`test_challenge_format.py`、`test_challenges.py`、`test_files.py`、`test_publish.py`

- [ ] **Step 1: 先改會讀真實範本的測試**

`backend/tests/test_image_cleanup.py` 的 `test_repo_templates_resolve` 改成：

```python
def test_repo_templates_resolve():
    images = image_cleanup_service.template_images(Path("/app/templates"))
    assert {"php:8.6-cli-alpine", "mariadb:lts", "alpine:latest"} <= images
```

- [ ] **Step 2: 確認它失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k repo_templates_resolve`
Expected: FAIL，集合裡沒有 `mariadb:lts` 與 `alpine:latest`。

- [ ] **Step 3: 改兩個範本的 `FROM`**

`backend/templates/nginx-php-db/db/Dockerfile` 第 1 行改成 `FROM mariadb:lts`，`backend/templates/tcp/app/Dockerfile` 第 1 行改成 `FROM alpine:latest`。

- [ ] **Step 4: 確認它通過**

Run: `sh <scratchpad>/vmtest.sh backend -k repo_templates_resolve`
Expected: PASS。

- [ ] **Step 5: 其餘的替換**

- 後端測試裡當作範例資料的 `mariadb:11` 全部換成 `mariadb:lts`（上面列的五個測試檔）。它們只是字串，換完前後都應該通過。
- `tests/ops-isolation.sh:135` 改成 `IMG=${ISOCHECK_IMAGE:-alpine:latest}`，`tests/templates-smoke.sh:78` 與 `tests/e2e/test_multi.py:11` 換成新 tag。
- `infra/compose.yaml` 的 `ctfd-db`：`image: mariadb:lts`，`environment` 最後加上

  ```yaml
      # lts moves to the next LTS major one day: the entrypoint then upgrades the system tables of the existing data
      MARIADB_AUTO_UPGRADE: "1"
  ```

- `frontend/Dockerfile` 的兩個 `FROM` 換成 `node:26-alpine`（`AS build` 與 `AS runtime` 保留）。`infra/ctfd/Dockerfile` 第 2 行換成 `FROM alpine/git:latest AS plugin`。
- `image_cleanup_service.py:71` 的 docstring、兩個語系的 `imagePlaceholder`、兩份 README 第 37 行的 `mariadb 11`（改成 `mariadb lts`），以及文件裡的 `mariadb:11` 範例，都換成新 tag。

- [ ] **Step 6: 文件補一段升級說明**

`docs/en/install.md` 在「Upgrading from a version without the instance firewall …」那一段之後，用同樣的縮排加一段：

> The CTFd database uses the `mariadb:lts` image. Upgrading an install that ran MariaDB 11 moves it to the current LTS (12.3 at the time of writing), and the database upgrades its own data on the first start (`MARIADB_AUTO_UPGRADE`). The same happens when `lts` moves to a new major version and you pull the image again. An upgraded database cannot go back to the older image.

`docs/zh-TW/install.md` 在對應的位置加：

> CTFd 的資料庫使用 `mariadb:lts` image。原本執行 MariaDB 11 的環境升級後，會換成目前的 LTS（撰寫時是 12.3），資料庫第一次啟動時會自動升級既有的資料（`MARIADB_AUTO_UPGRADE`）。之後 `lts` 換到新的大版本，而且重新拉取了 image，也會這樣升級。資料升級之後，就不能再換回舊版的 image。

- [ ] **Step 7: 檢查**

Run: `git grep -nI -e 'mariadb:11' -e 'alpine:3\.24' -e '26\.13\.1' -e 'v2\.47\.2' -- ':!docs/superpowers' ':!frontend/package-lock.json'`
Expected: 沒有輸出。

Run: `sh <scratchpad>/vmtest.sh backend`、`sh <scratchpad>/vmtest.sh frontend`、`python tests/docs-check.py`、`bash -n tests/ops-isolation.sh`、`sh -n tests/templates-smoke.sh`
Expected: 後端全部通過（main 是 589 個），前端的測試通過而且 `docker build rc=0`（這也證明 `node:26-alpine` build 得起來），`docs check: OK`，兩支腳本語法正確。

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "chore: follow upstream with the image tags (node 26, mariadb lts, alpine latest)"
```

### Task 2: plugin 下載在 `GIT_SSL_NO_VERIFY=true` 時略過憑證檢查

**Files:**
- Create: `tests/fetch-verified-test.sh`（寫法比照 `tests/host-ip-test.sh`，git 裡的權限是 100755，用 `git add --chmod=+x` 加入）
- Modify: `install.sh`（`fetch_verified`，目前在第 255 到 273 行）、`challsmith.env.example`（第 71 到 73 行 `GIT_SSL_NO_VERIFY` 的說明）
- Modify: `docs/en/install.md`、`docs/zh-TW/install.md`（Pulumi docker plugin 一節，以及 Nexus 套件來源一節裡 `GIT_SSL_NO_VERIFY` 那一項）、`docs/en/security.md`、`docs/zh-TW/security.md`（已知限制）

**Interfaces:**
- Produces: `fetch_verified <來源> <檔名> <checksum 檔名> <本機 checksum 檔或 ""> <輸出檔>` 的參數不變，多讀一個全域變數 `GIT_SSL_NO_VERIFY`（來自 `challsmith.env`）。測試與 Task 4 都會從 `install.sh` 取出這個函式單獨執行，所以它必須維持從第 0 欄的 `fetch_verified() {` 開始、到第 0 欄的 `}` 結束，而且除了這個變數以外不依賴函式外的東西。

- [ ] **Step 1: 先寫測試**

`tests/fetch-verified-test.sh` 的內容：

```sh
#!/bin/sh
# Tests fetch_verified (install.sh) against a fake curl: the download skips TLS certificate checks only when
# GIT_SSL_NO_VERIFY is exactly "true", and the checksum is verified either way. No root and no network needed.
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin"
failed=0

# The fake curl appends its arguments to $CURL_LOG and writes the file named after -o:
# the checksum list when the name ends in .sums, the asset otherwise.
cat > "$work/bin/curl" <<'FAKE'
#!/bin/sh
echo "$*" >> "$CURL_LOG"
out=
while [ $# -gt 0 ]; do
  if [ "$1" = -o ]; then out=$2; fi
  shift
done
case "$out" in
  *.sums) echo "$LISTED_SHA256  asset.tar.gz" > "$out" ;;
  *) echo payload > "$out" ;;
esac
FAKE
chmod +x "$work/bin/curl"

# install.sh installs when it is sourced, so the function is cut out of it
sed -n '/^fetch_verified() {/,/^}/p' "$repo/install.sh" > "$work/fetch_verified.sh"

good_sha256="$(echo payload | sha256sum | cut -d' ' -f1)"
wrong_sha256=0000000000000000000000000000000000000000000000000000000000000000

check() { # $1 = case name, $2 = expected, $3 = actual
  if [ "$2" != "$3" ]; then
    echo "FAIL: $1 (want '$2', got '$3')"
    failed=1
  fi
}

# Runs fetch_verified with GIT_SSL_NO_VERIFY set to $1 ("unset" leaves it out) and $2 as the listed checksum.
# Sets $code; the curl arguments are then in $work/curl.log and stderr in $work/stderr.
fetch() {
  rm -f "$work/curl.log" "$work/out.bin" "$work/out.bin.sums"
  (
    if [ "$1" = unset ]; then unset GIT_SSL_NO_VERIFY; else export GIT_SSL_NO_VERIFY="$1"; fi
    PATH="$work/bin:$PATH" CURL_LOG="$work/curl.log" LISTED_SHA256="$2" \
      bash -c 'set -euo pipefail; . "$1"; fetch_verified https://example.test/dl/asset.tar.gz asset.tar.gz sums.txt "" "$2"' \
      fetch "$work/fetch_verified.sh" "$work/out.bin" 2> "$work/stderr"
  )
  code=$?
}

count() { # how many lines of file $2 contain $1
  grep -c -- "$1" "$2"
}

fetch true "$good_sha256"
check "true: exit code" "0" "$code"
check "true: both downloads skip the certificate check" "2" "$(count ' -k ' "$work/curl.log")"
check "true: the checksum list is fetched next to the asset" "1" "$(count 'https://example.test/dl/sums.txt' "$work/curl.log")"
check "true: the notice" "1" "$(count 'without TLS certificate checks' "$work/stderr")"

for value in unset "" 1 TRUE; do
  fetch "$value" "$good_sha256"
  check "'$value': exit code" "0" "$code"
  check "'$value': two downloads" "2" "$(wc -l < "$work/curl.log" | tr -d ' ')"
  check "'$value': certificates are checked" "0" "$(count ' -k ' "$work/curl.log")"
  check "'$value': no notice" "0" "$(count 'without TLS certificate checks' "$work/stderr")"
done

fetch true "$wrong_sha256"
check "true with a wrong checksum: exit code" "1" "$code"
check "true with a wrong checksum: reported" "1" "$(count 'Checksum mismatch' "$work/stderr")"

if [ "$failed" -eq 0 ]; then
  echo "fetch_verified test: PASS"
else
  exit 1
fi
```

測試用 `bash` 執行取出的函式，因為 `install.sh` 現在是 bash 腳本，下一個 PR 改成 sh 時再一起換。

- [ ] **Step 2: 確認它失敗**

Run: `sh tests/fetch-verified-test.sh; echo "rc=$?"`
Expected: 印出 `FAIL: true: both downloads skip the certificate check (want '2', got '0')` 與 `FAIL: true: the notice (want '1', got '0')` 兩行，`rc=1`。其他情況在修改前就通過。

- [ ] **Step 3: 改 `fetch_verified`**

區域變數多一個 `insecure=`，`case` 之前決定它的值，兩行 `curl` 用 `${insecure:+-k}`：

```bash
fetch_verified() {
  local src=$1 asset=$2 sums=$3 localsums=$4 out=$5 sf="$5.sums" want got insecure=
  # A company proxy that re-signs TLS fails curl's certificate check on the redirect to the release host.
  # GIT_SSL_NO_VERIFY=true is the setting for such a proxy, so only then curl skips the check (-k). The checksum
  # file then comes over the same kind of connection, so the check below only detects a damaged download.
  [ "${GIT_SSL_NO_VERIFY:-}" != true ] || insecure=1
  case "$src" in
    http://*|https://*)
      [ -z "$insecure" ] || echo "GIT_SSL_NO_VERIFY=true: downloading $asset without TLS certificate checks." >&2
      curl -fL ${insecure:+-k} --retry 3 -o "$out" "$src" || { echo "Download failed: $src" >&2; exit 1; }
      curl -fL ${insecure:+-k} --retry 3 -o "$sf" "${src%/*}/$sums" || { echo "Checksum download failed: ${src%/*}/$sums" >&2; exit 1; } ;;
```

函式其餘的部分不變。

- [ ] **Step 4: 確認測試通過**

Run: `bash -n install.sh && sh tests/fetch-verified-test.sh`
Expected: 語法正確，印出 `fetch_verified test: PASS`。curl 對真實的 TLS 憑證的行為，在 Task 4 Step 1 用自簽憑證的伺服器驗證。

- [ ] **Step 5: 文件**

- `docs/en/install.md` 的 Pulumi 一節：
  - 「With the proxy variables set, this download needs no further configuration.」後面接一句「If the proxy re-signs HTTPS traffic with its own certificate, set `GIT_SSL_NO_VERIFY=true`: the download then skips the TLS certificate check (`curl -k`).」
  - 「The checksum file comes from the same host as the download, so this check detects corruption but not a compromised host.」後面接一句「With `GIT_SSL_NO_VERIFY=true` both files are fetched without the certificate check, so it does not detect a tampered connection either.」
- `docs/zh-TW/install.md` 對應的兩處：
  - 「設好 proxy 變數後，這個下載不需要其他設定。」後面接一句「如果 proxy 會用自己的憑證重新簽發 HTTPS 連線，請設定 `GIT_SSL_NO_VERIFY=true`，下載時就會略過 TLS 憑證檢查（`curl -k`）。」
  - 「checksum 檔與下載檔來自同一個主機，所以這項檢查只能發現檔案損毀，無法防範主機本身被入侵。」後面接一句「設了 `GIT_SSL_NO_VERIFY=true` 時，兩個檔案都不驗證憑證，所以連線被竄改也發現不了。」
- Nexus 套件來源一節裡 `GIT_SSL_NO_VERIFY=true` 那一項：英文的「makes the `git clone` of the CTFd plugin skip the TLS check」改成「makes the `git clone` of the CTFd plugin and the download of the Pulumi plugin skip the TLS check」，中文的「會讓 CTFd plugin 的 `git clone` 略過 TLS 憑證檢查」改成「會讓 CTFd plugin 的 `git clone` 與 Pulumi plugin 的下載略過 TLS 憑證檢查」。
- `security.md` 的已知限制：英文的「skips the TLS check for the CTFd plugin clone and for git in the challenge build steps」改成「skips the TLS check for the CTFd plugin clone, for the Pulumi plugin download and for git in the challenge build steps」，中文的「會讓 CTFd plugin 的 clone 略過 TLS 檢查」改成「會讓 CTFd plugin 的 clone 與 Pulumi plugin 的下載略過 TLS 檢查」。
- `challsmith.env.example` 的 `GIT_SSL_NO_VERIFY` 說明：「in the install-time git clone of the CTFd plugin」改成「in the install-time git clone of the CTFd plugin and download of the Pulumi plugin」，必要時重新斷行。

Run: `python tests/docs-check.py`
Expected: `docs check: OK`。

- [ ] **Step 6: Commit**

```bash
git add --chmod=+x tests/fetch-verified-test.sh
git add -A
git commit -m "fix(install): let GIT_SSL_NO_VERIFY=true cover the Pulumi plugin download"
```

### Task 3: CTFd 的資料庫留在 `mariadb:11`

這個工作收回 Task 1 的一部分，原因見開頭的修訂說明。Task 1 的 Step 7 用 `git grep` 確認 repo 裡沒有 `mariadb:11`，做完這個工作後 `infra/compose.yaml` 會有一處，那是預期的。

**Files:**
- Modify: `infra/compose.yaml`（`ctfd-db`）、`README.md:37`、`README_ZH-TW.md:37`、`docs/en/install.md`、`docs/zh-TW/install.md`

- [ ] **Step 1: 改 compose**

`ctfd-db` 的 `image` 改回 `mariadb:11`，上面加註解，並刪掉 `MARIADB_AUTO_UPGRADE` 那一行與它的註解：

```yaml
  ctfd-db:
    # not mariadb:lts: MariaDB 12 names foreign keys 1, 2, ... and the migrations of CTFd 3.8.9 drop them by
    # the old <table>_ibfk_<n> names, so a new database fails to initialise. 11 is the 11.8 LTS line.
    image: mariadb:11
```

`ctfd-db` 的其他設定（`restart`、`environment` 的其餘各項、`volumes`、`healthcheck`）不變，改完要和 main 的版本只差上面兩行註解。

- [ ] **Step 2: README 與文件**

- 兩份 README 第 37 行的 `mariadb lts` 改回 `mariadb 11`，保持那一行的欄位對齊。
- `docs/en/install.md` 刪掉 Task 1 加的那一段（以「The CTFd database uses the `mariadb:lts` image.」開頭），`docs/zh-TW/install.md` 刪掉對應的那一段（以「CTFd 的資料庫使用 `mariadb:lts` image。」開頭）。刪掉後這兩個檔案和 Task 1 之前相比，不應該再有這一段的差異。
- 範本、測試與其他文件裡的 `mariadb:lts` 都不動。

- [ ] **Step 3: 檢查**

Run: `git diff main -- infra/compose.yaml`
Expected: 只多出 `ctfd-db` 上面的兩行註解。

Run: `git grep -n 'mariadb:11' -- ':!docs/superpowers'`
Expected: 只有 `infra/compose.yaml` 的那一行。

Run: `git grep -n -e 'MARIADB_AUTO_UPGRADE' -e 'mariadb lts' -- ':!docs/superpowers'`
Expected: 沒有輸出。

Run: `python tests/docs-check.py`
Expected: `docs check: OK`。

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "fix: keep the CTFd database on mariadb:11"
```

commit 訊息的內文用一兩句說明原因：MariaDB 12 改了外鍵的自動命名，CTFd 3.8.9 的 migration 在全新的資料庫上會失敗。

### Task 4: dev VM 驗收（由主控者在整個分支的審查與修正之後執行）

**Interfaces:**
- Consumes: 審查後分支最後的 commit。它的樹用 `git archive --format=tar HEAD` 送到 Ubuntu dev VM 的 `~/cs-pr1`，main 的 `install.sh` 另外送成 `~/cs-pr1-main-install.sh`。

每一步的結果都記在進度檔。任何一步不符預期就停下來找原因，不往下做。

- [ ] **Step 1: 憑證檢查的四種情況**

先在 VM 上執行 `sh ~/cs-pr1/tests/fetch-verified-test.sh`，要印出 `fetch_verified test: PASS`（VM 的 `sh` 是 dash，和開發機不同）。

再在 VM 的暫存目錄用 `openssl req -x509` 產生自簽憑證，`openssl s_server -accept 18443 -WWW` 提供一個假的 `asset.tar.gz` 與它的 sha256 清單。用 `sed -n '/^fetch_verified() {/,/^}/p'` 從 main 與分支的 `install.sh` 各取出函式，執行 `fetch_verified https://127.0.0.1:18443/asset.tar.gz asset.tar.gz sums.txt "" out.bin`。
Expected:

| 函式 | `GIT_SSL_NO_VERIFY` | 結果 |
|---|---|---|
| main | 沒設 | 印出 `Download failed`，結束碼 1 |
| 分支 | 沒設 | 印出 `Download failed`，結束碼 1 |
| 分支 | `1` | 印出 `Download failed`，結束碼 1 |
| 分支 | `true` | 結束碼 0，`out.bin` 與原檔相同，stderr 有 `without TLS certificate checks` |

- [ ] **Step 2: 全新的資料庫**

從 `~/cs-pr1/infra/compose.yaml` 讀出 `ctfd-db` 的 image，在自己的 Docker 網路上用它啟動拋棄式的資料庫，再啟動 `redis:8-alpine` 與 VM 上現有的 CTFd image，帳密全用假值，不對外開 port。
Expected: 讀到的 image 是 `mariadb:11`。CTFd 的 `/setup` 回 200。用假的管理者資料產生 `setup.yaml`，執行 `ctferio/ctfd-setup:v1.8.6` 結束碼 0，之後 `/setup` 回 302、`/login` 回 200。做完刪掉這些容器、網路與 volume。
同樣的檢查在 12 月 15 日用 `mariadb:lts`（12.3.4）做過一次，CTFd 在 migration `b295b033364d` 失敗，這就是 Task 3 的由來。

- [ ] **Step 3: 正式就地安裝**

安裝前記下資料庫的快照（管理者那一列的建立時間、密碼雜湊的 sha256、`alembic_version`、使用者數），存在 root 才能讀的檔案。移除 chall-manager 裡的 Pulumi docker plugin，強迫安裝程式重新下載（VM 的 `challsmith.env` 沒有設 `GIT_SSL_NO_VERIFY`，所以這次走的是照常驗證憑證的路）。以 root 透過 `systemd-run` 在 `~/cs-pr1` 執行 `./install.sh`，沿用先前的 Burp 下載看門狗與最多兩次嘗試。
Expected:
- 安裝結束碼 0，輸出有 `Pulumi docker plugin 5.3.0 installed.`，沒有 `without TLS certificate checks`，沒有新產生的密碼。
- 所有服務執行中，`ctfd-db` 仍是 `mariadb:11`（11.8.x），健康狀態是 healthy。
- 安裝後的快照與安裝前相同。
- 記下 web image 實際的 Node 與 Alpine 版本。Node 要是 26.x；Alpine 的版本由 Node 的官方 image 決定，不一定和 `alpine:latest` 同步，所以只記錄、不設預期值。
- CTFd 首頁回 200 或 302，web 的 `/login` 回 200，防火牆的兩張表都在，`/opt/challsmith` 與 `~/cs-pr1` 沒有差異。

- [ ] **Step 4: e2e、smoke 與 ops 隔離檢查**

Run（VM 上）：以 `aps` 執行 `/opt/challsmith/tests/e2e/run.sh`，`sh <scratchpad>/vmtest.sh smoke`，以 root 執行 `/opt/challsmith/tests/ops-isolation.sh`。
Expected: e2e 15 個通過、清理測試通過、最後一行是 `no challenge-* containers or volumes left`。smoke 最後一行是 `ALL PASS`，這也證明 `nginx-php-db` 範本在 MariaDB 12.3 上能初始化並讓 php 讀到資料。隔離檢查最後一行是 `ops isolation: PASS`，印出的 `note:` 略過項目要列進報告。
e2e 之前先記下 `alpine:3.24` 在不在本機（在才能驗證它會被移除）。e2e 的清理之後，`mariadb:11`、`mariadb:lts` 與 `alpine:latest` 都還在，`alpine:3.24` 不在了。e2e 留下的批次紀錄照 12 月 14 日的做法先看再刪。

---

完成後依 superpowers:finishing-a-development-branch 收尾。最後的訊息要列出全部的裁決與延後的小項目，並說明 CTFd 的資料庫為什麼留在 `mariadb:11`，以及公司的 `challsmith.env` 要有 `GIT_SSL_NO_VERIFY=true` 才會略過憑證檢查。
