# 文件重組、截圖與 CTFd 首頁 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** README 改成中英兩個門口，細節拆到 `docs/en/` 與 `docs/zh-TW/` 的同名文件，加上每種語言四張截圖，並把新人說明放進 CTFd 首頁。

**Architecture:** 內容從現有的 `README.md`、`README_ZH-TW.md` 搬到八份同名文件，只搬移、拆段、刪重複，事實不變。`tests/docs-check.py` 檢查兩個語言資料夾一致、連結有效。CTFd 首頁內容放在 `infra/ctfd/index.md`，由 ctfd-setup 的 `pages.additional` 在每次安裝時套用。

**Tech Stack:** Markdown、Python 3 標準函式庫（unittest）、ctfd-setup v1.8.6、Playwright（截圖，只在 VM 上執行，不進 repo）。

**Spec:** `docs/superpowers/specs/2026-12-07-docs-restructure-design.md`

## Global Constraints

- 結構與檔名固定：`docs/<lang>/{install,authoring,sync,release,reference,troubleshooting,security,development}.md`，`<lang>` 為 `en` 與 `zh-TW`，兩邊檔名完全相同；圖片在 `docs/images/<lang>/{challenge-list,editor,publish,ctfd-instance}.png`；根目錄 `README.md`、`README_ZH-TW.md`、`SECURITY.md`。不新增 `CONTRIBUTING.md`，不動 `docs/superpowers/`。
- 章節去向照 spec 的對照表。內容只搬移、拆段與刪掉重複，事實（指令、變數名稱、port、路徑、版本、行為描述）一字不改。
- 每份文件第一行是切換語言的連結：英文 `English | [繁體中文](../zh-TW/<同名>.md)`，中文 `[English](../en/<同名>.md) | 繁體中文`；README 用 `English | [繁體中文](README_ZH-TW.md)` 與 `[English](README.md) | 繁體中文`。接著一兩句說明這頁寫給誰、可以做什麼。
- 原本以章節名稱互相引用的句子（`(see "Security notes")`、「見「安全注意事項」」）一律改成指向新檔案的相對連結。
- 一般段落不超過約 300 個字元一行（表格列與程式碼區塊除外），太長的拆成短段落或條列。
- README 首頁約 60 到 80 行：一段介紹、主截圖（`challenge-list.png`）、功能重點、架構圖、四步驟快速安裝、文件索引表。`SECURITY.md` 只有幾行說明與兩個語言 `security.md` 的連結，不寫回報漏洞的方式。
- 中文用台灣用語與專案用詞（「發佈」「instance」「新人」），寫完以 `python C:/Users/csf/.claude/skills/zh-tw-writing/scripts/check_zh.py <檔案>` 檢查，不能有 AI 腔、標點與中國用語的提醒（「文件」「通過」這類看語意判斷的詞依語意決定）。
- 公開 repo 不能出現 VM 的真實 IP 或任何帳密；截圖上的 IP 一律換成 `192.168.56.20`。每張圖約 100 KB 以內，超過就裁切到重點區域。
- commit 訊息用英文，結尾加上實作者自己模型的 `Co-Authored-By`，檔案用 LF，不 push。
- VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh` 使用，不讀 `.env`、`challsmith.env`、`nexus.credentials`；只有 controller 執行 install.sh。

## Review Focus

- 搬移時漏掉事實：舊 README 的每個 inline code（指令、變數、路徑）都要出現在新文件裡（Task 4、Task 5 的覆蓋檢查）。
- 舊的章節名稱引用沒改成連結，讀者照著找不到（Task 4、Task 5 以 grep 檢查 `see "` 與「見「」）。
- 中英文件結構漂移：某份文件只改了一種語言（Task 1 的檢查腳本，Task 5 跑到全綠）。
- 截圖洩漏 VM 的真實 IP（Task 3 截圖前斷言畫面文字已不含真實 IP）。
- CTFd 首頁變成兩個 `index` 頁面、或 Markdown 沒有被渲染（Task 2 的 controller 檢查點）。

---

### Task 1: 文件一致性檢查腳本

**Files:**
- Create: `tests/docs-check.py`、`tests/test_docs_check.py`

**Interfaces:**
- Produces：`python tests/docs-check.py [ROOT]`（`ROOT` 預設為 repo 根目錄）。全部通過時印出 `docs check: OK` 並以 0 結束；否則每個問題印一行，以 1 結束。檢查範圍：`docs/en/` 與 `docs/zh-TW/` 的 `.md` 檔案清單相同；同名檔案以 `#` 開頭的標題行數相同（程式碼區塊內的不算）；`README.md`、`README_ZH-TW.md`、`SECURITY.md` 與兩個語言資料夾所有 `.md` 裡的相對連結與圖片都指向存在的檔案（略過 `http://`、`https://`、`mailto:`、只有 `#錨點` 的連結，去掉 `#` 之後的部分再檢查，程式碼區塊內的不算）。

- [ ] **Step 1: 寫測試** `tests/test_docs_check.py`（unittest，每個測試在暫存目錄建一棵小 repo，以 subprocess 執行 `python tests/docs-check.py <暫存目錄>`）：
  - `test_ok`：兩邊都有 `a.md`（標題數相同），README 連到 `docs/en/a.md` 與一張存在的圖片，另有 `https://example.com` 與 `#top` 連結 → 結束碼 0，輸出含 `docs check: OK`。
  - `test_missing_translation`：`docs/zh-TW/` 少了 `b.md` → 結束碼 1，輸出含 `b.md`。
  - `test_heading_mismatch`：`a.md` 兩邊標題數不同 → 結束碼 1，輸出含 `a.md`。
  - `test_broken_links`：連到不存在的 `docs/en/nope.md` 與 `docs/images/en/nope.png` → 結束碼 1，輸出含兩個目標；放在 ``` 程式碼區塊裡的壞連結不列出。

- [ ] **Step 2: `python tests/test_docs_check.py` 確認失敗**（腳本不存在）。

- [ ] **Step 3: 實作 `tests/docs-check.py`**，只用標準函式庫（`pathlib`、`re`、`sys`），連結以 Markdown 的 `[文字](目標)` 與 `![替代文字](目標)` 判斷。寫法以人為本，一個檢查一個函式。

- [ ] **Step 4: `python tests/test_docs_check.py` 全部通過。**

- [ ] **Step 5: Commit** `test(docs): check that both language folders match and links resolve`

### Task 2: CTFd 首頁的新人說明

**Files:**
- Create: `infra/ctfd/index.md`
- Modify: `infra/ctfd/setup.yaml.tmpl`、`infra/compose.yaml`（ctfd-setup 的 volumes）

**Interfaces:**
- Produces：`infra/ctfd/index.md` 掛進 ctfd-setup 為 `/ctfd-index.md`；Task 4、Task 5 的 install.md 會說明首頁內容以這個檔案為準。

- [ ] **Step 1: 寫 `infra/ctfd/index.md`**：最上方一行跳到英文段落的連結，接著是 spec「CTFd 首頁」的中文內容一字不改，只做兩處替換：「按下啟動按鈕，建立你自己的題目環境」改成「按下 Launch the challenge，建立你自己的題目環境」，「先關掉題目環境再重新啟動」改成「先按 Destroy 關掉題目環境，再重新啟動」。之後是完整的英文版（同樣的段落與按鈕文字，英文標題用 `# Welcome to the challsmith training environment`），兩段之間以 `---` 分隔。
- [ ] **Step 2: `setup.yaml.tmpl`** 加上：

```yaml
pages:
  additional:
    - title: 'challsmith'
      route: 'index'
      format: 'markdown'
      content:
        from_file: /ctfd-index.md
```

- [ ] **Step 3: compose**：ctfd-setup 的 volumes 加 `- ./ctfd/index.md:/ctfd-index.md:ro`。
- [ ] **Step 4: 檢查**：以 `python -c "import yaml; yaml.safe_load(open('infra/ctfd/setup.yaml.tmpl'))"`（或在 VM 上）確認 YAML 合法；`index.md` 以 zh-tw-writing 的檢查腳本檢查中文段落。
- [ ] **Step 5: Commit** `feat(ctfd): trainee instructions on the CTFd home page`
- [ ] **Step 6（controller 檢查點）**：把分支就地安裝到 VM，以 CTFd admin API 確認 `route` 為 `index` 的頁面只有一個、內容含「歡迎來到 challsmith 練習環境」，並用瀏覽器確認首頁有渲染成標題與清單。若 ctfd-setup 另建了一頁，停下來另行決定做法。

### Task 3: 截圖

**Files:**
- Create: `docs/images/en/{challenge-list,editor,publish,ctfd-instance}.png`、`docs/images/zh-TW/` 同名四張

**Interfaces:**
- Produces：八張圖，Task 4、Task 5 以相對路徑引用。

- [ ] **Step 1: 在 VM 上準備示範資料**（透過 web app 的 API，截圖腳本放在 scratchpad，不進 repo）：以範本建立三到四題示範題目，分屬兩個以上分類，題名看起來像真的練習題；至少發佈其中一題；在 CTFd 註冊一個示範帳號並啟動那題的 instance。
- [ ] **Step 2: 用 Playwright 截圖**，視窗 1280×800、預設主題，`NEXT_LOCALE` cookie 分別設 `en` 與 `zh-TW`；CTFd 依瀏覽器語言顯示，沒有中文介面時兩種語言都用英文畫面。四個畫面：題目列表、題目編輯頁（檔案樹加服務設定）、發佈進度與記錄、CTFd 題目視窗（含連線位址）。
- [ ] **Step 3: 遮蔽 IP**：截圖前以 `page.evaluate` 把畫面文字中的真實 VM IP（由 `GET /api/settings/network` 的 `host_ip` 取得，不印出）換成 `192.168.56.20`，並斷言 `page.inner_text("body")` 已不含真實 IP，失敗就不截圖。
- [ ] **Step 4: 收尾**：刪除示範題目、示範帳號與 instance；確認每張圖約 100 KB 以內（超過就裁切）；在本機用 Read 工具逐張看過，確認沒有真實 IP、沒有帳密、畫面完整。
- [ ] **Step 5: Commit** `docs: screenshots of the web app and CTFd`

### Task 4: 英文文件

**Files:**
- Create: `docs/en/*.md`（八份）、`SECURITY.md`
- Modify: `README.md`（改成首頁）、`cleanup.sh:3`（`see the README` 改成 `see docs/en/release.md`）

**Interfaces:**
- Consumes：Task 1 的 `tests/docs-check.py`、Task 2 的 `infra/ctfd/index.md`、Task 3 的英文截圖。
- Produces：英文文件的標題結構，Task 5 的中文文件必須逐份對齊（同樣的標題數）。

- [ ] **Step 1: 依 spec 的對照表把 `README.md` 的內容搬到八份文件**，依 Global Constraints 加語言連結、開頭說明、拆長段落、把章節名稱引用改成連結；`authoring.md` 引用 `editor.png` 與 `publish.png`；`install.md` 加一段說明 CTFd 首頁以 `infra/ctfd/index.md` 為準、在 CTFd 管理介面修改會在下次安裝時被覆蓋；`development.md` 說明 `python tests/docs-check.py` 與 `python tests/test_docs_check.py` 的用途與執行方式。
- [ ] **Step 2: 寫新的 `README.md` 首頁與 `SECURITY.md`**（內容依 Global Constraints），首頁引用 `docs/images/en/challenge-list.png` 與 `ctfd-instance.png`。
- [ ] **Step 3: 覆蓋檢查**：舊 README 的每個 inline code 都要出現在新的英文文件裡，以下指令沒有輸出才算通過（列出的項目要補回，或在報告裡逐一說明為何刻意刪除）：

```bash
python - <<'EOF'
import re, subprocess, pathlib
old = subprocess.run(["git", "show", "main:README.md"], capture_output=True, text=True, encoding="utf-8").stdout
new = "".join(p.read_text(encoding="utf-8") for p in [pathlib.Path("README.md"), pathlib.Path("SECURITY.md"), *pathlib.Path("docs/en").glob("*.md")])
for span in sorted(set(re.findall(r"`([^`\n]+)`", old))):
    if span not in new:
        print(span)
EOF
```

- [ ] **Step 4: 其他檢查**：`grep -n 'see "' README.md docs/en/*.md` 沒有輸出；一般段落沒有超過 300 個字元的行；`python tests/docs-check.py` 只列出 `docs/zh-TW` 缺檔的問題（Task 5 會補齊）。
- [ ] **Step 5: Commit** `docs: split the README into docs/en`

### Task 5: 中文文件

**Files:**
- Create: `docs/zh-TW/*.md`（八份）
- Modify: `README_ZH-TW.md`（改成首頁）

**Interfaces:**
- Consumes：Task 4 的英文文件結構（逐份同樣的標題數）、Task 3 的中文截圖。

- [ ] **Step 1: 依同一張對照表把 `README_ZH-TW.md` 的內容搬到八份同名文件**，段落與標題對齊英文版；英文版在 Task 4 新寫的段落（開頭說明、首頁、CTFd 首頁的說明）譯成中文。
- [ ] **Step 2: 寫新的 `README_ZH-TW.md` 首頁**，引用 `docs/images/zh-TW/` 的圖。
- [ ] **Step 3: 覆蓋檢查**：同 Task 4 Step 3 的指令，改成比對 `main:README_ZH-TW.md` 與 `README_ZH-TW.md` 加 `docs/zh-TW/*.md`，沒有輸出才算通過。
- [ ] **Step 4: 其他檢查**：`grep -n '見「' README_ZH-TW.md docs/zh-TW/*.md` 沒有章節名稱式的引用；每份中文文件以 zh-tw-writing 檢查腳本檢查；`python tests/docs-check.py` 印出 `docs check: OK`。
- [ ] **Step 5: Commit** `docs: split the Chinese README into docs/zh-TW`

### Task 6: 驗收（controller 執行）

- [ ] **Step 1:** `python tests/test_docs_check.py` 與 `python tests/docs-check.py` 通過。
- [ ] **Step 2:** `git diff main --stat` 與內容檢查：沒有 VM 的真實 IP 或網段、沒有帳密；八張圖都在約 100 KB 以內。
- [ ] **Step 3:** VM 就地安裝後 CTFd 首頁只有一個、顯示新人說明；完整 e2e 通過。
- [ ] **Step 4:** 開 PR 後在 GitHub 上看 README 與幾份 docs 的呈現（圖片、連結、表格）。
