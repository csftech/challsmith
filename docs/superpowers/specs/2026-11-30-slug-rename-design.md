# 題目 slug 改名

## 目的

出題後要能調整 slug。目前 `PUT /challenges/{slug}` 遇到 `challenge.yml` 的 slug 和網址不同時會回 `slug_immutable`，編輯頁也沒有 slug 欄位。

## 現況與影響

- CTFd、instance 與發布紀錄都用 id 關聯（`ctfd_id`、`challenge_id`），檔案、排序與 `sync_hash` 都在同一筆資料上，改名不影響這些。
- image 名稱是 `{prefix}/{slug}-{服務}:{hash}`。改名後下次發布用新名稱並更新 CTFd，舊 image 由清理功能移除，在那之前 CTFd 仍可用。
- `challenge.yml` 含 slug，改名後內容 hash 改變，題目顯示「已變更」，重新發布即同步。
- Git 匯出只寫入資料夾、不刪除，改名或刪除的題目，舊資料夾會留在 repo，下次匯入時被當成新題目。

## 做法

1. 編輯頁的 meta 表單加上 slug 欄位。存檔時 slug 不同就是改名：
   - 檢查格式與保留字，名稱已存在時回 409 `slug_taken`，發布中回既有的 publishing 錯誤。
   - 更新該筆資料的 slug，存檔後前端以 `router.replace` 跳到 `/c/<新 slug>`。
2. 待刪除清單：改名時記下舊 slug，在 web 刪除題目時記下它的 slug，存成一筆 setting（`git_pending_deletions`，slug 陣列）。
3. Git 匯出時，先刪除清單裡的資料夾，再寫入現有題目，所以清單裡的 slug 若又被新題目使用，會照常寫入新內容。匯出成功時清空清單，條件與更新 `sync_hash` 相同（已 push，或沒有變更），失敗則保留，下次再刪。
4. Git 匯入預覽遇到清單裡的 slug 時，標成新狀態 `deleted_here`，套用時一律略過，避免在匯出前匯入，把舊題目又建回來。

## 不做

- 備份檔匯入不套用待刪除清單：備份通常是還原到另一台 VM，改名前的備份用舊 slug 還原會多出一題，寫進 README。
- 不做 slug 的歷史紀錄或轉址，舊網址直接 404。

## 測試

- service：改名成功（資料、檔案、`ctfd_id`、`sync_hash` 跟著走）、名稱已存在 409、保留字、發布中拒絕。
- sync：改名與刪除會加入清單；匯出刪除舊資料夾並清空清單；push 失敗保留清單；清單中的 slug 被新題目重用時照常寫入；預覽標示 `deleted_here`，套用略過。
- e2e：改名後重新發布，CTFd 同一題（同 id）的 image 換成新名稱。
