# 在 web 重新建置 scenario

## 目的

scenario（`single`、`multi`）目前只在 `install.sh` 的最後由 `infra/scenarios/push.sh` 建置並推送，安裝中途失敗時 registry 就沒有 scenario，要補只能整個重跑 `install.sh`。web 上要有一個按鈕，重新建置並推送 scenario。新增 scenario 不在這次範圍。

## 做法比較

- A（採用）：在 api 容器裡建置。api 以 `docker build --output type=local` 編譯兩個 scenario，再用 Python 直接呼叫 registry API 推送成 OCI artifact，`install.sh` 也改成呼叫同一段程式，`push.sh` 與 oras 一併移除，只留一套實作。
- B：api 透過 docker.sock 起一個掛載主機 `/opt/challsmith` 的輔助容器執行 `push.sh`。可以沿用現有腳本，但要處理主機路徑、檔案擁有者（aps 的 uid）與 oras 的網路，兩套環境容易不一致。
- C：主機上加 systemd path unit，api 寫入觸發檔，由主機以 aps 身分執行 `push.sh`。要多一個 unit、共用目錄與記錄檔，也比較難把結果回傳給 web。

## 設計（A）

1. `infra/scenarios/Dockerfile`：以 `golang:1.27-alpine` 建置，`CGO_ENABLED=0 GOOS=linux GOTOOLCHAIN=local`，用 BuildKit cache mount 保存 module 與 build cache，最後一層 `FROM scratch` 只放 `single/main`、`multi/main`。`GOPROXY`、`GOSUMDB` 以 secret 帶入（`--mount=type=secret,id=goproxy,env=GOPROXY,required=false`，`gosumdb` 同理），不用 build arg，所以網址不會出現在 build cache 的中繼資料裡，空值即 Go 預設。
   - `nexus_util.SECRET_IDS` 加入 `goproxy`、`gosumdb`，內容分別是 `NEXUS_GOPROXY`、`NEXUS_GOSUMDB`，沒有設定時為空檔。題目發布本來就會傳入所有 secret，所以作者的 Go 題目也能用同樣的寫法，README 的 Go 範例改成掛這兩個 secret，範本與 smoke test 一併更新。
2. api image 加入 `COPY infra/scenarios /app/scenarios`，compose 的 build context 本來就是 repo 根目錄。
3. `DockerOps.build` 支援 `--output type=local,dest=<dir>` 與 build arg，沿用 client 端 proxy。
4. `RegistryClient.push_artifact(repo, tag, files, artifact_type)`：上傳 blob 與空的 config（`application/vnd.oci.empty.v1+json`），再 PUT manifest，`artifactType` 為 `application/vnd.ctfer-io.scenario`，每個檔案的 layer media type 為 `application/vnd.ctfer-io.file`，並帶 `org.opencontainers.image.title`，格式與現在 oras 推送的相同，`Pulumi.yaml` 由程式產生。
5. `scenario_service.rebuild(docker, registry, log)`：建置、推送 `challsmith/scenarios/{single,multi}:v1`，接著清除 chall-manager 的 OCI 快取並重啟它（以 compose label 找容器，做法同 `install.sh` 現在的兩行）。tag 維持 `v1` 覆寫，因為每個 CTFd 題目都存著 `:v1` 的參照。
6. 入口：
   - web：清理頁新增「Scenario」區塊，顯示兩個 scenario 目前的 digest，以及「重新建置」按鈕，`POST /scenarios/rebuild` 同步執行並回傳記錄，與清理的模式相同。
   - CLI：`python -m app.cli.scenarios`，`install.sh` 改用 `dc exec -T api python -m app.cli.scenarios`。
7. 保護：發布或清理進行中時拒絕，沿用清理的 gate lock。正在執行的 instance 不受影響，重啟的幾秒內建立 instance 可能失敗，按鈕旁會說明。

## 移除

`infra/scenarios/push.sh`、`install.sh` 的 oras 下載，以及 `challsmith.env.example` 的 `ORAS_TARBALL`、`ORAS_CHECKSUMS`。設定時安裝程式會警告。

## 測試

- registry：用 httpx MockTransport 驗證上傳順序與 manifest 內容。
- service：建置失敗時不推送也不重啟，發布中拒絕。
- VM：全新安裝由新的 CLI 推送 scenario，e2e 能建立 instance；在 web 按下重新建置後，e2e 仍通過。
