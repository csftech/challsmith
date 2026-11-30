# 在 web 重新建置 scenario Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 清理頁可以一鍵重新建置並推送 `single`、`multi` 兩個 scenario；`install.sh` 改用同一段程式，移除 `push.sh` 與 oras。

**Architecture:** api 以 `docker build --output type=local` 編譯 `/app/scenarios`（scenario 原始碼放進 api image），`GOPROXY`、`GOSUMDB` 以 BuildKit secret 帶入；`RegistryClient.push_artifact` 直接呼叫 registry API 推送 OCI artifact；`scenario_service.rebuild` 串起建置、推送、清 chall-manager 快取與重啟，由 `POST /scenarios/rebuild` 與 `python -m app.cli.scenarios` 共用。

**Tech Stack:** FastAPI、httpx2（`import httpx2 as httpx`，既有寫法）、docker CLI + buildx（api image 內）、Go 1.27（`golang:1.27-alpine`）、Next.js 16、next-intl。

**Spec:** `docs/superpowers/specs/2026-11-30-scenario-rebuild-design.md`

## Global Constraints

- 分層：routes → services → repositories／clients，模組以帶後綴的名稱匯入（`from app.services import scenario_service`），不用 `as`（`httpx2 as httpx` 是既有例外）。
- scenario 位置與 tag 固定：`challsmith/scenarios/single:v1`、`challsmith/scenarios/multi:v1`，覆寫同一個 tag。
- artifact 格式：manifest `artifactType` 為 `application/vnd.ctfer-io.scenario`，每個檔案一層，media type `application/vnd.ctfer-io.file`，帶 `org.opencontainers.image.title` annotation，檔案是 `main` 與 `Pulumi.yaml`。必須與現在 oras 1.4.0 推送的 manifest 一致（Task 2 Step 1 先擷取）。
- `Pulumi.yaml` 內容沿用 `push.sh`：`name: <single|multi>`、`runtime: {name: go, options: {binary: ./main}}`。
- Go 建置：`CGO_ENABLED=0 GOOS=linux GOTOOLCHAIN=local`；`GOPROXY`、`GOSUMDB` 只用 secret（`--mount=type=secret,id=goproxy,env=GOPROXY,required=false`、`id=gosumdb,env=GOSUMDB`），不用 build arg。
- 公司 proxy 只給 `docker build` 的 client（`Settings.proxy_env`），不進 `RUN`。
- 發布或清理進行中拒絕重建，重建中也拒絕發布與清理（共用清理的 gate 與 mark）。
- 測試只用假帳密。commit 結尾 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`，LF，不 push。
- 後端測試 `sh backend/tests/run.sh`、前端 `docker build frontend`、安裝 `sudo ./install.sh`、e2e `sudo -u aps -H /opt/challsmith/tests/e2e/run.sh`，都在 dev VM 上執行。

## Review Focus

- 建置失敗（Go 編譯錯、拉不到 image）：不推送、不重啟 chall-manager，registry 上原本的 scenario 保持不變，錯誤回到 web。
- 只有一個 scenario 推送成功、第二個失敗：不重啟，回報失敗，下次重建可以重來（tag 覆寫）。
- chall-manager 容器找不到（stack 名稱不同或沒在跑）：推送已完成，回報明確錯誤而不是無聲成功。
- 發布進行中按下重建：409，不開始建置。
- `NEXUS_GOPROXY` 未設定：secret 為空檔，`GOPROXY` 為空字串時 Go 使用預設值，建置成功。

---

### Task 1: Go 的 Nexus secret

**Files:**
- Modify: `backend/app/utils/nexus_util.py`（`SECRET_IDS`、`render`）
- Modify: `README.md`、`README_ZH-TW.md`（Go 範例與 secret 數量）
- Test: `backend/tests/test_nexus.py`

**Interfaces:**
- Produces：`SECRET_IDS == ("nexus_apk", "pip_conf", "npmrc", "goproxy", "gosumdb")`；`render(env, creds)["goproxy"] == env.get("NEXUS_GOPROXY", "")`，`gosumdb` 同理（原樣、不加帳密，未設定為空字串）。

- [ ] **Step 1: 測試**：`test_go_secrets_are_the_raw_urls`（設定兩個值時原樣輸出，且帶 creds 時也不含帳密）、`test_go_secrets_empty_when_unset`；`test_no_config_all_empty` 不用改。
- [ ] **Step 2: 在 VM 跑測試，確認失敗。**
- [ ] **Step 3: 實作**，並把 README（EN + zh-TW）的 Go 範例改成：

```dockerfile
# Go
RUN --mount=type=secret,id=goproxy,env=GOPROXY,required=false \
    --mount=type=secret,id=gosumdb,env=GOSUMDB,required=false \
    CGO_ENABLED=0 GOOS=linux go build ./...
```
  說明文字的「三個 BuildKit secret」改成五個並列出 `goproxy`、`gosumdb`。
  - Ruling：spec 提到範本與 smoke test 一併更新，但目前沒有任何 Go 範本，`tests/templates-smoke.sh` 只傳範本會用到的 secret，所以兩者都不改。
- [ ] **Step 4: 在 VM 跑 `sh backend/tests/run.sh`，全部通過。**
- [ ] **Step 5: Commit**：`feat(nexus): pass GOPROXY and GOSUMDB as build secrets`

### Task 2: registry 推送與 docker 輔助方法

**Files:**
- Modify: `backend/app/clients/registry_client.py`
- Modify: `backend/app/clients/docker_client.py`
- Test: `backend/tests/test_registry_client.py`（新檔）、`backend/tests/test_docker_client.py`

**Interfaces:**
- Produces（Task 3 使用）：
  - `RegistryClient.push_artifact(repo: str, tag: str, files: dict[str, bytes], artifact_type: str, file_type: str) -> str`：回傳 manifest digest。
  - `DockerOps.build_output(context_dir: Path, dest: Path, log: Log, secrets: dict[str, Path] | None = None, proxy_env: dict[str, str] | None = None) -> None`：`docker build --progress=plain --output type=local,dest=<dest> [--secret ...] <context>`，proxy 只給這個子程序。
  - `DockerOps.service_container(project: str, service: str, log: Log) -> str`：以 `docker ps -q --filter label=com.docker.compose.project=<project> --filter label=com.docker.compose.service=<service>` 找容器 id，找不到時 raise `DockerError`。
  - `DockerOps.exec(container: str, cmd: list[str], log: Log) -> None`、`DockerOps.restart(container: str, log: Log) -> None`。

- [ ] **Step 1: 擷取現在的 manifest**：在 VM 執行 `curl -s -H 'Accept: application/vnd.oci.image.manifest.v1+json' http://127.0.0.1:5000/v2/challsmith/scenarios/single/manifests/v1`，把結果貼進 report，`push_artifact` 的 manifest 欄位（`mediaType`、`artifactType`、`config`、layer 的 `mediaType` 與 annotations）照它寫，digest 與時間戳記除外。
- [ ] **Step 2: 測試**（`httpx.MockTransport` 記錄請求）
  - `test_push_artifact_uploads_blobs_then_manifest`：每個檔案與空 config 各一次 `POST /v2/<repo>/blobs/uploads/`（回 202 + `Location`）與 `PUT <location>?digest=sha256:<hex>`（body 為內容）；最後 `PUT /v2/<repo>/manifests/<tag>`，`Content-Type: application/vnd.oci.image.manifest.v1+json`，body 的 layers 依檔名排序、title 正確、digest 與 size 對得上；回傳值為 manifest 的 sha256。
  - `test_push_artifact_raises_on_registry_error`：manifest PUT 回 400 → `RegistryError`，訊息不含檔案內容。
  - `test_build_output_passes_dest_secrets_and_proxy`、`test_service_container_missing_raises`（沿用 `test_docker_client.py` 的 monkeypatch 寫法）。
- [ ] **Step 3: 在 VM 跑測試，確認失敗。**
- [ ] **Step 4: 實作。** blob 上傳用 monolithic upload（POST 取得 Location，再 PUT 帶 `digest` 參數）；Location 可能是相對或絕對網址，兩種都要處理。
- [ ] **Step 5: 在 VM 跑 `sh backend/tests/run.sh`，全部通過。**
- [ ] **Step 6: Commit**：`feat(clients): push OCI artifacts and export build output`

### Task 3: scenario 建置服務、API 與 CLI

**Files:**
- Create: `infra/scenarios/Dockerfile`
- Modify: `.dockerignore`（加 `!infra/scenarios/` 與 `infra/scenarios/bin`）
- Modify: `backend/Dockerfile`（`base` stage 加 `COPY infra/scenarios /app/scenarios`）
- Create: `backend/app/services/scenario_service.py`
- Create: `backend/app/api/routes/scenarios.py`；Modify: `backend/app/main.py`
- Create: `backend/app/cli/scenarios.py`
- Modify: `backend/app/services/cleanup_service.py`（`_begin`/`_end` 改名為 `begin`/`end`，呼叫處一併改）
- Modify: `backend/app/core/config.py`（`scenarios_dir`，預設 `/app/scenarios`）
- Test: `backend/tests/test_scenarios.py`（新檔）

**Interfaces:**
- Consumes：Task 1 的 `goproxy`、`gosumdb` secret；Task 2 的 `push_artifact`、`build_output`、`service_container`、`exec`、`restart`。
- Produces（Task 4、5 使用）：
  - `scenario_service.NAMES = ("single", "multi")`、`TAG = "v1"`、`REPO = "challsmith/scenarios"`
  - `scenario_service.status(registry) -> dict[str, str | None]`：每個 scenario 的 `v1` digest，沒有時為 `None`。
  - `scenario_service.rebuild(db: Session, docker, registry, log) -> dict`：回傳 `{"single": digest, "multi": digest}`。
  - `GET /scenarios` → `status`；`POST /scenarios/rebuild` → `{"digests": {...}, "log": [行...]}`。
  - `python -m app.cli.scenarios`：重建並印出記錄，失敗時 exit 1。

- [ ] **Step 1: `infra/scenarios/Dockerfile`**：`FROM golang:1.27-alpine AS build`，`WORKDIR /src`，`COPY . .`，一個 `RUN` 掛兩個 secret 與 `--mount=type=cache,target=/go/pkg/mod`、`--mount=type=cache,target=/root/.cache/go-build`，以 Global Constraints 的環境變數編譯 `./single`、`./multi` 到 `/out/<name>/main`；`FROM scratch` 只 `COPY --from=build /out/ /`。
- [ ] **Step 2: 測試**（fake docker 在 `build_output` 時寫出 `dest/single/main`、`dest/multi/main`；fake registry 記錄 `push_artifact`）
  - `test_rebuild_pushes_both_then_restarts`：兩次 push，files 為 `{"main", "Pulumi.yaml"}` 且 `Pulumi.yaml` 內容正確，接著對 chall-manager 執行 `rm -rf /root/.cache/chall-manager/oci` 再 restart；只傳 `goproxy`、`gosumdb` 兩個 secret 與 `settings.proxy_env`。
  - `test_rebuild_failure_pushes_nothing`：`build_output` raise → 沒有 push、沒有 restart，錯誤往上傳。
  - `test_second_push_failure_skips_restart`
  - `test_missing_chall_manager_is_an_error`：pushes 完成，`service_container` raise → rebuild raise。
  - `test_rebuild_refused_while_publishing`（API）：有 running publish → `POST /scenarios/rebuild` 409；`test_publish_refused_while_rebuilding`：mark 存在時 start_run 拒絕。
  - `test_status_reports_digests`：一個有 digest、一個 `None`。
- [ ] **Step 3: 在 VM 跑測試，確認失敗。**
- [ ] **Step 4: 實作**
  - `rebuild`：`cleanup_service.begin(db)` 取得 gate 與 mark，`try/finally` 呼叫 `end(db)`；暫存目錄寫 secrets（`nexus_util.write_secrets` 後只留 `goproxy`、`gosumdb`）；`build_output` → 依序 `push_artifact` → `service_container("challsmith", "chall-manager")` → `exec` 清快取 → `restart`。
  - route：`POST /scenarios/rebuild` 收集 log 行一起回傳，`DockerError`/`RegistryError` 轉成 `BadGateway(code="scenario_rebuild_failed")`，訊息含錯誤尾端幾行。
  - CLI：仿 `app/cli/cleanup.py`，不需要確認提示。
- [ ] **Step 5: 在 VM 跑 `sh backend/tests/run.sh`，全部通過；`docker build -f backend/Dockerfile --target runtime .` 成功且 image 內有 `/app/scenarios/go.mod`。**
- [ ] **Step 6: Commit**：`feat(scenarios): rebuild and push the scenarios from the api`

### Task 4: install.sh 改用 api，移除 push.sh 與 oras

**Files:**
- Delete: `infra/scenarios/push.sh`
- Modify: `install.sh`、`challsmith.env.example`、`README.md`、`README_ZH-TW.md`

- [ ] **Step 1: install.sh**
  - 移除 oras 的版本、下載與驗證段落，以及 `push.sh` 的呼叫和其後清快取、重啟 chall-manager 的兩行，改成 `dc exec -T api python -m app.cli.scenarios`（失敗時中止安裝並提示看上方記錄）。
  - Pulumi docker plugin 的下載保留（`fetch_verified` 仍在用）。
  - 舊設定提示：`ORAS_TARBALL`、`ORAS_CHECKSUMS` 有值時印警告，寫法同 `GOPROXY` 那行。
  - rsync 與 `.dockerignore` 對 `infra/scenarios/bin` 的排除保留（舊安裝留下的目錄）。
- [ ] **Step 2: env 範例與 README（EN + zh-TW）**：刪除 `ORAS_*` 說明；安裝步驟與公司網路段落不再提 oras；說明 scenario 由 api 建置，以及清理頁的重新建置（Task 5）。
- [ ] **Step 3: 驗證**（dev VM）：`sudo ./uninstall.sh --volumes --yes` 後 `sudo ./install.sh` rc 0；`/opt/challsmith/bin/oras` 不存在；Task 2 Step 1 的 curl 取得的 manifest 與舊格式欄位一致；e2e 全部通過（instance 能建立代表 chall-manager 接受新的 artifact）。
- [ ] **Step 4: Commit**：`refactor(install): build the scenarios through the api`

### Task 5: 清理頁的 Scenario 區塊

**Files:**
- Create: `frontend/app/api/scenarios/route.ts`（GET）、`frontend/app/api/scenarios/rebuild/route.ts`（POST），寫法同 `frontend/app/api/cleanup/route.ts`
- Modify: `frontend/app/cleanup/page.tsx`
- Modify: `frontend/messages/en.json`、`frontend/messages/zh-TW.json`

- [ ] **Step 1: 頁面**：清理頁上方加一個區塊，標題「Scenario」，列出 `single`、`multi` 的 digest 前 12 碼（`null` 顯示「未建置」），一個「重新建置」按鈕（執行中停用並顯示進行中），完成後重新讀取 digest 並以可收合的 `<pre>` 顯示記錄；錯誤用 `errorText`。按鈕旁一行說明：重建會重啟 chall-manager，正在執行的 instance 不受影響，重啟的幾秒內建立 instance 可能失敗。
- [ ] **Step 2: 語系**：清理頁命名空間加入上述文字（en 與 zh-TW），錯誤碼 `scenario_rebuild_failed` 加到錯誤訊息。
- [ ] **Step 3: 驗證**（dev VM）：`docker build frontend` 通過；`sudo ./install.sh` 後在清理頁按下重新建置，digest 顯示、記錄出現；之後 e2e 全部通過。
- [ ] **Step 4: Commit**：`feat(web): rebuild the scenarios from the cleanup page`
