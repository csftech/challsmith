# 文件重組、截圖與 CTFd 首頁的新人說明

## 目的

README 中英文各 300 行，英文版約 6,350 字，有 39 行超過 300 個字元，最長一行 1,558 個字元。同一份文件同時寫給安裝者、出題者、維護者與審查安全的人，讀者很難找到自己需要的部分。新人（`ops`）目前則完全沒有說明，而監聽位址功能上線後，他們要從另一台 Kali VM 攻擊，需要知道的事情變多了。

這次把 README 改成門口，細節依讀者要做的事拆到 `docs/` 底下，加上幾張網站截圖，並把新人說明放進 CTFd 首頁。

不做的事：文件網站產生器（MkDocs、Docusaurus）、`CONTRIBUTING.md`、翻譯 `docs/superpowers/` 裡的設計文件與計畫，以及改寫內容本身。內容只搬移、拆段與刪掉重複，事實不變。

## 使用者已決定的事

- 全部文件中英對照（選項 A），用資料夾區分語言。
- 新人說明放進 CTFd 首頁，不另寫文件。中文內容已確認（見下方「CTFd 首頁」）。
- 截圖選幾張大型專案常放的就好，不要太多。

## 結構

```
README.md              英文首頁
README_ZH-TW.md        中文首頁，內容與英文版對應
SECURITY.md            簡短說明，連到兩種語言的 security.md
docs/
  en/
    install.md         安裝、解除安裝、公司網路、Nexus 套件來源
    authoring.md       出題流程、題目列表、範本、設定頁、在 Dockerfile 用 Nexus、PECL
    sync.md            Git 與備份
    release.md         發佈前清理、交付 VM
    reference.md       手動建立題目、flag 的讀法、single 與 multi 的鍵
    troubleshooting.md 疑難排解、已知限制
    security.md        安全模型（port、ops 防火牆、隔離）
    development.md     測試與開發
  zh-TW/
    （檔名與 en/ 完全相同）
  images/
    en/                英文介面截圖
    zh-TW/             中文介面截圖
  superpowers/         設計文件與計畫，維持原樣
```

現有章節的去向：

| 現在的章節 | 新位置 |
|---|---|
| 開頭介紹、系統架構 | README（架構圖保留，各服務的細節併入 development.md） |
| 安裝、解除安裝、公司網路、Nexus 套件來源 | install.md |
| 出題流程、題目列表、範本、設定頁段落、在 Dockerfile 用 Nexus、PECL | authoring.md |
| git 與備份 | sync.md |
| 發佈前清理 | release.md |
| 手動建立題目、flag 的讀法、single 與 multi 的鍵 | reference.md |
| 測試 | development.md |
| 疑難排解、已知限制 | troubleshooting.md |
| 安全注意事項 | security.md |

## 寫法

- 兩個語言資料夾用一樣的檔名，文件之間的連結兩種語言寫法相同。每頁第一行放切換語言的連結，接著用一兩句話說明這頁寫給誰、可以做什麼。
- 大段文字拆成短段落或條列。超過約 300 個字元的一行，原則上都要拆。
- 中文版用台灣用語與專案用詞（「發佈」「instance」「新人」），寫完以 zh-tw-writing 的檢查腳本檢查。
- README 首頁大約 60 到 80 行：一段介紹、主截圖、功能重點、架構圖、四步驟快速安裝、文件索引表。
- `SECURITY.md` 放在根目錄，因為 GitHub 只認得根目錄、`docs/`、`.github/` 這幾個位置，認得才會顯示在 Security 分頁。內容只有幾行說明與兩個語言的連結。

## 一致性檢查

新增 `tests/docs-check.py`，只用 Python 標準函式庫，檢查三件事：

- `docs/en/` 與 `docs/zh-TW/` 的檔案清單相同。
- 同名檔案的各級標題數量相同。
- 所有相對連結（含圖片）指向存在的檔案。

`development.md` 說明怎麼執行它。專案目前沒有 CI，所以這個檢查由人工或驗收步驟執行。

## 截圖

每種語言四張，放在 `docs/images/<語言>/`：

| 檔名 | 畫面 | 放在 |
|---|---|---|
| `challenge-list.png` | 題目列表 | README 首頁主圖 |
| `editor.png` | 題目編輯頁（檔案樹加服務設定） | authoring.md |
| `publish.png` | 發佈進度與記錄 | authoring.md |
| `ctfd-instance.png` | 新人在 CTFd 看到的題目視窗與連線位址 | README 首頁與 CTFd 首頁說明 |

- 用 Playwright 在 dev VM 上以範本建立示範題目後截圖，視窗 1280×800，預設主題。
- 截圖前把畫面上的真實 IP 換成範例位址 `192.168.56.20`，公開 repo 不能出現 VM 的 IP。
- 截圖腳本不放進 repo，介面改版時再重拍。
- 每張圖控制在約 100 KB 以內。

## CTFd 首頁

- 內容放在 `infra/ctfd/index.md`，由 install.sh 產生的 `setup.yaml` 以 ctfd-setup 的 `pages.additional` 設定成 `route: index` 的頁面，格式為 Markdown。ctfd-setup v1.8.6 的 schema 支援這個欄位（`title`、`route`、`format`、`content`）。實作時要先在 VM 上確認它會更新 CTFd 原本的首頁，而不是另外建一頁。
- 同一頁先放中文，再放英文，最上方有跳到英文的連結。
- 每次執行 install.sh 都會依 `infra/ctfd/index.md` 更新首頁。要改內容請改這個檔案，在 CTFd 管理介面改的內容會在下次安裝時被覆蓋，install.md 會寫明這點。
- 文字中的「啟動按鈕」改成 plugin 畫面上的實際文字。v0.10.1 的按鈕是 `Launch the challenge`、`Renew`、`Destroy`，實作時以截圖確認。
- 中文內容即使用者確認過的草稿：

```markdown
# 歡迎來到 challsmith 練習環境

這台 VM 上的 CTFd 是你解題、送 flag 的地方，攻擊則從另一台 Kali VM 發動。

## 開始之前
1. 在這台 VM 的瀏覽器開啟 http://127.0.0.1:8000，也就是這個頁面。
2. 按右上角的 Register 註冊自己的帳號。每個人的題目環境與 flag 都不同，請不要共用帳號。
3. 確認 Kali VM 和這台 VM 在同一個虛擬網路裡，Kali 要連得到這台 VM 的 IP。

## 怎麼解一題
1. 在 Challenges 頁面點開題目，按下啟動按鈕，建立你自己的題目環境。
2. 等幾秒後，題目下方會出現連線位址，例如 `http://192.168.56.20:32768` 或 `nc 192.168.56.20 32768`。
3. 從 Kali 連這個位址解題，這台 VM 的瀏覽器也開得了。
4. flag 的格式是 `APS{...}`，找到後貼回題目送出。

## 題目環境的規則
- 題目環境預設約 10 分鐘後自動關閉，實際時間以題目顯示為準。要繼續就再啟動一次，新的環境是全新的，port 也會改變，之前的進度不會保留。
- 只攻擊題目給的位址與 port，不要掃描或攻擊這台 VM 的其他服務、CTFd 本身或其他人的題目環境。
- 連線位址如果顯示成 `http://VM-IP:32768`，代表系統沒偵測到這台 VM 的 IP。請在終端機執行 `ip -4 addr` 查出 IP，再自行替換 `VM-IP`。

## 這台 VM 的限制
- 這台 VM 連不到網際網路，也連不到公司內網。要查資料或下載工具，請用 Kali 或自己的電腦。
- 已安裝 Burp Suite，第一次啟動時請選 Community Edition。BApp Store 與更新無法使用。

## 遇到問題
題目環境啟動失敗或連不上時，先關掉題目環境再重新啟動，仍然不行請聯絡出題者。
```

## 驗證

- `python tests/docs-check.py` 通過。
- 中文文件以 zh-tw-writing 的檢查腳本檢查，沒有 AI 腔、標點與中國用語的問題。
- 以 `git diff` 確認新文件沒有出現 VM 的真實 IP。
- 在 VM 上就地重新安裝後，CTFd 首頁顯示新人說明，而且只有一個首頁，完整 e2e 也照常通過。
- 在 GitHub 上看 README 與幾份 docs 的呈現（PR 頁面即可）。

## 交給實作者決定

各份文件內的段落順序與小標題、README 功能重點的寫法、截圖裡示範題目的名稱與內容。
