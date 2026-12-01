# 重建 scenario 時即時顯示輸出

## 目的

清理頁按下「重新建置」後，要等整個建置結束才看得到記錄，而且記錄收在「建置記錄」摺疊區塊裡。冷建置如果超過前端轉送請求的 300 秒上限，頁面會顯示無法連線，建置卻仍在背景進行。改成和發布題目一樣：按下後立刻出現輸出視窗，每秒更新，看得到建置進行到哪裡。

## 做法比較

- A（採用）：建置改在背景執行，輸出暫存在 api 的記憶體，`GET /scenarios/rebuild` 回傳狀態與記錄，前端每秒查一次。api 固定只跑一個 worker（`--workers 1`），而 api 重啟時重建本來就會中斷、閘門標記也會在啟動時清掉，記憶體裡的狀態跟著消失剛好一致，所以不需要資料表。
- B：新增資料表，或重用 `publish_runs`。行為與發布完全一致，也能保留歷史，但要 migration；`publish_runs.challenge_id` 不可為空，「有發布進行中」的判斷也會把重建算進去，改動面大，而重建只需要最近一次的結果。
- C：串流回應（SSE 或分塊傳輸）。前端的轉送路由要改成串流，而且離開頁面後就看不到進度，回來也接不上。

## 設計（A）

1. `scenario_service`
   - `start(db)`：取得閘門（沿用 `cleanup_service.begin`，發布、清理或另一個重建進行中時回 409），把狀態設為 `running`、清空記錄。
   - `run(db_factory, docker, registry_factory)`：在背景建置、推送、清除 chall-manager 的快取並重啟它，每行輸出附加到記錄。任何例外都記一行 `FAILED: <原因>`，狀態為 `failed`。最後先釋放閘門，再把狀態設為 `succeeded` 或 `failed`，前端看到結束時就能再按一次。registry client 在背景裡自己建立、用完關閉，因為請求的 dependency 會在背景工作開始前關閉。
   - `current()`：`{"status": "idle" | "running" | "succeeded" | "failed", "log": "<文字>"}`，還沒重建過時是 `idle`。
   - `rebuild(db, docker, registry, log)` 保留給 CLI（`install.sh` 使用），和背景工作共用同一段建置與推送程式。
2. 路由：`POST /scenarios/rebuild` 回 202 和目前狀態；新增 `GET /scenarios/rebuild`。502 `scenario_rebuild_failed` 不再使用，失敗改由狀態和記錄呈現，這個錯誤碼從前後端一併移除。
3. 前端
   - 發布頁的輪詢抽成共用 hook `usePolledRun(path, nonce)`：路徑或 nonce 改變時立即查一次，狀態為 `running` 時每秒再查；4xx 停止，其他錯誤連續 5 次停止。發布頁的行為不變。
   - 清理頁 Scenario 區塊：進入頁面時查一次重建狀態，進行中就接著輪詢，所以重建途中離開再回來仍看得到輸出。按下重新建置後開始輪詢。輸出用和發布頁相同的 `<pre class="log">`，自動捲到最底。按鈕維持「重新建置」並在進行中停用，旁邊顯示「建置中…／重建完成／重建失敗」，和發布頁的寫法相同。結束後重新讀取 digest。
   - digest 讀取失敗時顯示錯誤，兩個項目顯示「—」，不再一直停在「Loading…」。
   - 移除「建置記錄」摺疊區塊和它的翻譯。

## 不在這次範圍

CTFd 管理員密碼改為隨機產生、安裝前檢查 env 是否遺失，之後另外處理。

## 測試

- 後端：路由測試改成 POST 回 202 後，再以 GET 讀結果（TestClient 會在回應後把背景工作跑完）。涵蓋成功、建置失敗、registry 連線錯誤、檔案錯誤、未預期的例外、閘門在成功與失敗後都釋放、發布中與重建中再按都回 409、registry client 用完關閉、未曾重建時為 `idle`。
- 前端：typecheck、node 測試（兩種語言的翻譯鍵一致）、docker build。
- VM：原地升級安裝後用 Playwright 確認：按下後輸出視窗出現且行數持續增加、按鈕停用、完成後顯示「重建完成」並更新 digest；重建途中離開頁面再回來仍看得到輸出；發布頁發布一題仍正常顯示輸出與「發佈成功」；zh-TW 文字正確。
