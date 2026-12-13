# 一次發佈多題 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 出題者在題目列表勾選多題（或全選目前顯示的題目），一次交給伺服器依畫面上的順序逐題發佈，已發佈而且沒有修改的題目在輪到時略過，關掉瀏覽器也會跑完。

**Architecture:** 新增 `publish_batches` 與 `publish_batch_items` 兩張表（migration `0003`）。`publish_batch_service.create_batch` 拿清理用的 gate 鎖檢查互斥後建立批次，路由再用 `BackgroundTasks` 啟動 `run_batch`，它逐題呼叫既有的 `publish_service.start_run` 與 `run_publish`，所以每一題仍是一筆一般的 `PublishRun`。取消與執行函式都先鎖住批次的資料列，`cleanup_service.refuse_if_publishing` 把執行中的批次算進去，api 啟動時把執行中的批次標成中斷。前端題目列表加上勾選框、操作列、確認視窗與進度區塊，進度用既有的 `usePolledRun` 每 2 秒查一次 `GET /publish-batches/latest`。

**Tech Stack:** Python 3／FastAPI／Pydantic 2／SQLAlchemy 2／Alembic、PostgreSQL、Next.js 16／React 19／next-intl、pytest、node:test，e2e 用 pytest 與 requests，VM 驗收用 Playwright。

**Spec:** `docs/superpowers/specs/2026-12-13-bulk-publish-design.md`（「我做的決定」13 項都要遵守）

## Global Constraints

- 每一題都經過 `publish_service.start_run` 與 `run_publish`，`publish_service.py` 不修改，所以建置用的 secret、proxy 處理與記錄裡的密碼遮蔽都和單題發佈相同。
- 資料表 `publish_batches`（`id`、`status`、`cancel_requested`、`created_at`、`finished_at`）與 `publish_batch_items`（`id`、`batch_id`、`challenge_id`、`slug`、`name`、`position`、`status`、`note`、`run_id`）。外鍵：`batch_id` 為 ON DELETE CASCADE，`challenge_id` 與 `run_id` 為 ON DELETE SET NULL。
- 狀態：批次 `running`、`finished`、`cancelled`、`interrupted`；項目 `waiting`、`running`、`succeeded`、`failed`、`skipped`、`cancelled`。`note` 只存代碼 `up_to_date`、`deleted`、`interrupted`、`error` 或 `null`，文字由前端翻譯；非預期錯誤的原文只寫進 api 的 log，不進資料庫與畫面。
- 模組：`backend/app/models/publish_batch.py`（`PublishBatch`、`PublishBatchItem`）、`publish_batch_repository`、`publish_batch_service`、`publish_batch_schema`。三個路由加在既有的 `backend/app/api/routes/publish.py`，它已經以 `require_session` 掛載，`main.py` 不必註冊新的 router。
- API：
  - `POST /publish-batches`：body `{"slugs": [...]}`，1 到 2000 個字串（上限比照 `file_schema.PathsBody`），不接受其他欄位，否則 422。重複的 slug 只留第一個；有不存在的 slug 時回 400 `unknown_challenge`，訊息不回傳 slug。成功回 `{"batch_id": int}`。
  - `GET /publish-batches/latest`：回 `{"id", "status", "cancel_requested", "items": [{"slug", "name", "status", "note", "run_id"}]}`，`items` 依送來的順序；沒有任何批次時回 `null`。
  - `POST /publish-batches/{batch_id}/cancel`：回 `{"ok": true}`；批次不存在回 404 `publish_batch_not_found`；批次已結束時不做任何事。
- 互斥：建立批次與 `cleanup_service.begin` 都拿 `cleanup_service.lock_gate` 的 gate 鎖。有清理標記回 409 `cleanup_running`，已有 `running` 的批次回 409 `batch_running`。批次 `running` 時（包括兩題之間），`refuse_if_publishing` 照舊丟 `Conflict(cleanup_service.BUSY, code="publish_running")`，原因和單題發佈時相同。
- 執行：一次一題，依 `position`。是否略過在輪到時判斷：`status_of` 為 `published`，而且 CTFd 上還有這題（`ctfd_id` 在 `ctfd.list_positions()` 裡）。spec 沒提到 CTFd 上被手動刪掉的題目，列表把它顯示成「CTFd 上找不到」，確認視窗也不把它算進略過，所以照樣發佈。等同一題的單題發佈時每 `WAIT_SECONDS = 2` 秒檢查一次。要求過取消的批次一律以 `cancelled` 結束。題目以 `challenge_id` 追蹤，排隊期間改名照樣發佈，項目保留排隊時的 slug 與名稱。
- 前端：開啟列表時查一次 `GET /publish-batches/latest`，批次 `running` 時每 2000 ms 查一次。關閉結果記在 `localStorage` 的 `batchDismissed`（批次 id）。勾選框的三個標籤放在訊息的 `list` 區塊，其餘新文字放在新的 `batch` 區塊，新的錯誤碼放在 `errors` 區塊並補進 `backend/app/services/errors.py` 的 docstring。拖曳排序的規則不變。
- 分層：routes → services（負責交易）→ repositories（唯一查資料庫的地方）→ models，schema 放 `backend/app/schemas`。模組名稱帶層級後綴，以模組匯入、不用 `as`。
- 程式寫法以人為本：不寫需要拆解才看得懂的一行式，註解只寫程式看不出的原因，一行。
- 介面文字同時放進 `frontend/messages/en.json` 與 `zh-TW.json`，鍵一致（`frontend/lib/messages.test.ts` 會檢查），zh-TW 用台灣用語。
- 文件中英兩版逐份對齊，改完 `python tests/docs-check.py` 要是 `docs check: OK`。
- 測試方式：後端 `sh <scratchpad>/vmtest.sh backend <一個測試檔或一個 -k 字>`（參數不加引號，把工作目錄複製到 dev VM，用一次性的 Postgres 跑 `backend/tests/run.sh`）；前端 `sh <scratchpad>/vmtest.sh frontend`（docker build：typecheck、node 測試、next build）；文件在本機跑 `python tests/docs-check.py`；e2e 由 controller 在 dev VM 原地安裝後執行。
- 測試只用假資料，公開 repo 不能出現 VM 的真實 IP 或帳密，寫下來時一律用 192.168.x.y。commit 訊息用英文 conventional 格式，最後一行是 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`，檔案用 LF，不 push、不開 PR、不合併。VM 只能透過 scratchpad 的 `vm.sh`／`vmtest.sh`（`<scratchpad>` 由 controller 提供完整路徑），不開 `.env`、`challsmith.env` 與 `nexus.credentials`，只有 controller 執行 `install.sh`、e2e 與重新啟動。

## Review Focus

- 出題者在 CTFd 手動刪掉一題，列表顯示「CTFd 上找不到」：勾選它批次發佈時要重新建立，不能當成「已是最新」略過，確認視窗的略過題數也不算它（Task 2 的 `test_missing_on_ctfd_is_published_again`、Task 5 的 `skipCount` 測試）。
- 排隊期間改了 slug：輪到時以新的 slug 發佈，進度區塊照舊顯示排隊時的名稱（Task 2 的 `test_renamed_while_waiting_is_published_under_its_new_slug`）。
- 批次正在等同一題的單題發佈時按取消：下一次檢查就把這題標成取消並結束批次，不會卡在另一個發佈後面（Task 3 的 `test_cancel_while_waiting_for_a_single_publish`）。
- 勾選之後題目在另一個分頁被刪掉，或重新載入列表後不再顯示：已選題數只算畫面上的題目；送出的清單有已刪除的題目時回 400，什麼都不開始（Task 5 的 `chosen` 測試、Task 4 的 `test_post_with_a_deleted_challenge_starts_nothing`）。
- 新安裝、從沒跑過批次：`latest` 回 `null`，列表照常顯示，沒有錯誤訊息，也不持續查詢（Task 4 的 `test_latest_is_null_before_any_batch`、Task 5 的 `usePolledRun` 修改、Task 9 的第二項檢查）。

---

### Task 1: 資料表、模型與 repository

**Files:**
- Create: `backend/app/models/publish_batch.py`
- Create: `backend/alembic/versions/0003_publish_batches.py`
- Create: `backend/app/repositories/publish_batch_repository.py`
- Modify: `backend/app/models/__init__.py`（匯出兩個模型並加進 `__all__`）
- Test: `backend/tests/test_publish_batches.py`（新檔，Task 2 到 4 繼續加）

**Interfaces:**
- Produces:
  - `PublishBatch`：`id: int`、`status: str`、`cancel_requested: bool`（server default false）、`created_at`、`finished_at: datetime | None`，時間欄位用 `base.ts`，寫法同 `publish_run.py`。
  - `PublishBatchItem`：`id: int`、`batch_id: int`、`challenge_id: int | None`、`slug: str`、`name: str`、`position: int`、`status: str`、`note: str | None`、`run_id: int | None`，外鍵照 Global Constraints。
  - migration：`revision = "0003"`、`down_revision = "0002"`，docstring `"""publish batches"""`，欄位型別與 nullable 和模型一致，downgrade 先刪 `publish_batch_items` 再刪 `publish_batches`。
  - `publish_batch_repository`（caller 負責 commit）：
    - `add_running(db, entries: list[tuple[int, str, str]]) -> PublishBatch`：`entries` 是 `(challenge_id, slug, name)`，批次狀態 `running`，項目依 `entries` 的順序從 0 編 `position`、狀態 `waiting`，flush 後回傳。
    - `any_running(db) -> bool`、`get(db, batch_id: int) -> PublishBatch | None`、`latest(db) -> PublishBatch | None`（id 最大的一筆）
    - `get_for_update(db, batch_id: int) -> PublishBatch | None`：row lock 加 `populate_existing`，寫法同 `challenge_repository.get_by_slug_for_update`。
    - `items_of(db, batch_id: int) -> list[PublishBatchItem]`（依 `position`）、`next_waiting(db, batch_id: int) -> PublishBatchItem | None`（`position` 最小的 `waiting`）
    - `set_item(db, item_id: int, status: str, note: str | None = None) -> None`、`set_run(db, item_id: int, run_id: int) -> None`
    - `end(db, batch: PublishBatch, status: str) -> None`：設定狀態與 `finished_at = func.now()`。

- [ ] **Step 1: 寫會失敗的測試**

```python
from sqlalchemy import select

from app.models import PublishBatchItem, PublishRun
from app.repositories import challenge_repository, publish_batch_repository
from app.services import challenge_service


def seed(db, *slugs):
    for slug in slugs:
        challenge_service.create_challenge(db, slug, "php", slug.upper())
    return [challenge_repository.get_by_slug(db, slug) for slug in slugs]


def test_no_batch_yet(db):
    assert publish_batch_repository.latest(db) is None
    assert not publish_batch_repository.any_running(db)


def test_batch_round_trip(db):
    a, b = seed(db, "a", "b")
    batch = publish_batch_repository.add_running(db, [(b.id, "b", "B"), (a.id, "a", "A")])
    db.commit()
    assert publish_batch_repository.latest(db).id == batch.id
    assert (batch.status, batch.cancel_requested, batch.finished_at) == ("running", False, None)
    assert publish_batch_repository.any_running(db)
    rows = [(i.slug, i.name, i.position, i.status, i.note, i.run_id) for i in publish_batch_repository.items_of(db, batch.id)]
    assert rows == [("b", "B", 0, "waiting", None, None), ("a", "A", 1, "waiting", None, None)]
    assert publish_batch_repository.next_waiting(db, batch.id).slug == "b"


def test_deleting_a_challenge_keeps_its_item(db):
    (a,) = seed(db, "a")
    publish_run = PublishRun(challenge_id=a.id, status="failed")
    db.add(publish_run)
    batch = publish_batch_repository.add_running(db, [(a.id, "a", "A")])
    item = publish_batch_repository.items_of(db, batch.id)[0]
    publish_batch_repository.set_run(db, item.id, publish_run.id)
    publish_batch_repository.set_item(db, item.id, "failed")
    db.commit()
    challenge_repository.delete_challenge(db, a)  # the database also deletes its publish runs
    db.commit()
    db.expire_all()
    item = db.scalar(select(PublishBatchItem))
    assert (item.challenge_id, item.run_id, item.slug, item.name, item.status) == (None, None, "a", "A", "failed")
```

- [ ] **Step 2: 確認測試失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`
Expected: FAIL，無法匯入 `PublishBatchItem` 與 `publish_batch_repository`。

- [ ] **Step 3: 實作模型、migration 與 repository**

照 Interfaces 寫。`cancel_requested` 在模型用 `mapped_column(server_default=false())`，migration 用 `sa.Boolean`、`nullable=False`、`server_default=sa.false()`。

- [ ] **Step 4: 確認測試通過**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`，再跑完整的 `sh <scratchpad>/vmtest.sh backend`
Expected: 全部 PASS（conftest 的 TRUNCATE 會自動包含新表）。

- [ ] **Step 5: Commit**

```bash
git add backend/app/models backend/alembic/versions/0003_publish_batches.py backend/app/repositories/publish_batch_repository.py backend/tests/test_publish_batches.py
git commit -m "feat(publish): tables and repository for bulk publish" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 2: 建立批次與逐題發佈

**Files:**
- Create: `backend/app/services/publish_batch_service.py`
- Modify: `backend/app/repositories/challenge_repository.py`、`backend/app/services/errors.py`（docstring 的 publish 那行加上 `batch_running unknown_challenge publish_batch_not_found`）
- Test: `backend/tests/test_publish_batches.py`

**Interfaces:**
- Consumes: Task 1 的 repository；`publish_service.start_run(db, slug) -> int`、`publish_service.run_publish(db_factory, run_id, slug, docker, ctfd) -> None`；`cleanup_service.lock_gate`、`cleanup_service.cleanup_running`；`challenge_service.meta_of`、`status_of`、`current_hash`；`publish_run_repository.get_running`、`publish_run_repository.get`。
- Produces:
  - `challenge_repository.get(db, challenge_id: int) -> Challenge | None`、`challenge_repository.list_by_slugs(db, slugs: list[str]) -> list[Challenge]`（一次查詢，`slug.in_(...)`）。
  - `publish_batch_service.WAIT_SECONDS = 2`；`_wait() -> None` 只做 `time.sleep(WAIT_SECONDS)`，名稱固定，因為測試會換掉它。
  - `publish_batch_service.create_batch(db: Session, slugs: list[str]) -> int`
  - `publish_batch_service.run_batch(db_factory: Callable[[], Session], batch_id: int, docker: docker_client.DockerOps, ctfd: ctfd_client.CtfdClient) -> None`
  - `publish_batch_service.latest(db: Session) -> dict | None`：形狀照 Global Constraints 的 `GET /publish-batches/latest`。

- [ ] **Step 1: 寫會失敗的測試**

檔頭補上匯入（與既有的匯入合併）與共用的輔助函式：

```python
import pytest

from app.services import cleanup_service, publish_batch_service, publish_service
from app.services.errors import BadRequest, Conflict, NotFound
from test_publish import FakeCtfd, FakeDocker, factory


class FailFor(FakeDocker):
    """Fails only the builds of the given slugs."""

    def __init__(self, *slugs):
        super().__init__()
        self.slugs = slugs

    def build(self, context_dir, tag, log, secrets=None, proxy_env=None):
        self.fail_build = any(f"/{slug}-app:" in tag for slug in self.slugs)
        super().build(context_dir, tag, log, secrets, proxy_env)


def builds(docker):
    return [call[1] for call in docker.calls if call[0] == "build"]


def publish_now(db, slug):
    run_id = publish_service.start_run(db, slug)
    publish_service.run_publish(factory, run_id, slug, FakeDocker(), FakeCtfd())


def run(db, slugs, docker=None, ctfd=None):
    batch_id = publish_batch_service.create_batch(db, slugs)
    publish_batch_service.run_batch(factory, batch_id, docker or FakeDocker(), ctfd or FakeCtfd())
    return batch_id


def latest(db):
    db.expire_all()
    return publish_batch_service.latest(db)


def items(db):
    return [(i["slug"], i["status"], i["note"]) for i in latest(db)["items"]]
```

完整寫出的四個測試：

```python
def test_create_keeps_the_order_and_the_first_of_each_slug(db):
    seed(db, "a", "b")
    publish_batch_service.create_batch(db, ["b", "a", "b"])
    batch = latest(db)
    assert (batch["status"], batch["cancel_requested"]) == ("running", False)
    assert [(i["slug"], i["name"], i["status"], i["note"], i["run_id"]) for i in batch["items"]] == [
        ("b", "B", "waiting", None, None), ("a", "A", "waiting", None, None)]


def test_publishes_in_order_skips_up_to_date_and_goes_on_after_a_failure(db):
    seed(db, "a", "b", "c")
    publish_now(db, "a")
    docker = FailFor("b")
    run(db, ["b", "a", "c"], docker)
    assert items(db) == [("b", "failed", None), ("a", "skipped", "up_to_date"), ("c", "succeeded", None)]
    tags = builds(docker)
    assert len(tags) == 2 and "/b-app:" in tags[0] and "/c-app:" in tags[1]
    batch = latest(db)
    b_run, a_run, c_run = (i["run_id"] for i in batch["items"])
    assert batch["status"] == "finished" and a_run is None and b_run < c_run
    assert "boom" in db.get(PublishRun, b_run).log


def test_waits_for_a_single_publish_of_the_same_challenge(db, monkeypatch):
    seed(db, "a")
    single = publish_service.start_run(db, "a")
    batch_id = publish_batch_service.create_batch(db, ["a"])
    waits = []

    def single_publish_ends():
        waits.append(1)
        publish_service.run_publish(factory, single, "a", FakeDocker(), FakeCtfd())

    monkeypatch.setattr(publish_batch_service, "_wait", single_publish_ends)
    publish_batch_service.run_batch(factory, batch_id, FakeDocker(), FakeCtfd())
    assert waits == [1]
    assert items(db) == [("a", "skipped", "up_to_date")]  # judged only after the single publish ended


def test_a_single_publish_that_wins_the_race_is_waited_for(db, monkeypatch):
    seed(db, "a")
    real, calls, waits = publish_service.start_run, [], []

    def raced(session, slug):
        calls.append(slug)
        if len(calls) == 1:
            raise Conflict("a publish is already running for this challenge", code="publish_running")
        return real(session, slug)

    monkeypatch.setattr(publish_service, "start_run", raced)
    monkeypatch.setattr(publish_batch_service, "_wait", lambda: waits.append(1))
    run(db, ["a"])
    assert calls == ["a", "a"] and waits == [1]
    assert items(db) == [("a", "succeeded", None)]
```

其餘測試照下表寫。沒寫明時都用 `seed` 建立 php 題目，再用 `run(...)` 或 `create_batch` 加 `run_batch` 與 `FakeDocker()`、`FakeCtfd()` 執行：

| 測試 | 準備 | 斷言 |
|---|---|---|
| `test_create_rejects_an_unknown_slug` | `create_batch(db, ["a", "nope"])` | `BadRequest`、`code == "unknown_challenge"`、`"nope" not in str(e.value.detail)`、`latest(db) is None` |
| `test_create_refused_while_a_batch_runs` | 連續兩次 `create_batch(db, ["a"])` | 第二次是 `Conflict`、`code == "batch_running"` |
| `test_create_refused_while_cleaning` | 先 `cleanup_service.begin(db)` | `Conflict`、`code == "cleanup_running"`、`latest(db) is None` |
| `test_modified_while_waiting_is_published` | `publish_now(db, "a")`，建立批次後 `challenge_service.put_files` 加上 `services/app/note.txt` | `items(db) == [("a", "succeeded", None)]` |
| `test_missing_on_ctfd_is_published_again` | `publish_now(db, "a")` 後 `challenge_repository.update_by_slug(db, "a", {"ctfd_id": 7})` 並 commit（`FakeCtfd` 只列出 12），以 `FakeCtfd(missing=True)` 執行 | `[("a", "succeeded", None)]`、`ctfd.created` 不是空的 |
| `test_deleted_while_waiting_is_skipped` | 建立 `["a", "b"]` 後以 `challenge_repository.delete_challenge` 刪掉 b 並 commit | `[("a", "succeeded", None), ("b", "skipped", "deleted")]`、第二項的 `name == "B"` |
| `test_deleted_at_its_turn_is_skipped` | `monkeypatch` 把 `publish_service.start_run` 換成丟 `NotFound("challenge not found")` 的函式 | `[("a", "skipped", "deleted")]` |
| `test_renamed_while_waiting_is_published_under_its_new_slug` | 建立 `["a"]` 後以 `challenge_service.update_meta` 把 slug 改成 `a2` | `[("a", "succeeded", None)]`（項目保留排隊時的 slug）、`"/a2-app:" in builds(docker)[0]` |
| `test_an_unexpected_error_fails_the_item_and_the_batch_goes_on` | `start_run` 換成 slug 為 a 時丟 `RuntimeError("bug")`、其餘呼叫原本的函式，執行 `["a", "b"]` | `[("a", "failed", "error"), ("b", "succeeded", None)]`、批次 `finished`、`"bug" not in str(latest(db))` |

- [ ] **Step 2: 確認測試失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`
Expected: Task 2 的測試 FAIL，無法匯入 `publish_batch_service`。

- [ ] **Step 3: 實作**

`create_batch` 依序：
1. `list(dict.fromkeys(slugs))` 去掉重複，保留第一次出現的順序。
2. `cleanup_service.lock_gate(db)`。
3. `cleanup_service.cleanup_running(db)` 為真：`db.rollback()`（放掉 gate 鎖，同 `start_run`），丟 `Conflict`，訊息與 `start_run` 的相同，`code="cleanup_running"`。
4. `publish_batch_repository.any_running(db)` 為真：rollback，丟 `Conflict("a bulk publish is already running; wait for it to finish", code="batch_running")`。
5. `challenge_repository.list_by_slugs` 找不齊：rollback，丟 `BadRequest("some of the challenges do not exist", code="unknown_challenge")`。
6. `add_running`，名稱取 `challenge_service.meta_of(ch).name`，commit 後回傳批次 id。`add_running` 的 flush 或 commit 遇到 `IntegrityError`（題目剛好在這時被刪掉）時 rollback，丟第 5 點的錯誤，寫法同 `challenge_service.create_challenge`。

`run_batch` 重複下列步驟，直到第 1 步回傳 `None`。私有函式的名稱可以自訂，`_wait` 除外：
1. `_claim_next(db_factory, batch_id) -> tuple[int, int | None] | None`：一個交易裡先 `get_for_update` 鎖住批次（Task 3 的取消也鎖這一列），再取 `next_waiting`。沒有等待中的項目就 `end(db, batch, "finished")`、commit、回 `None`；有的話 `set_item(..., "running")`，在 commit 前讀出 id，回 `(item_id, challenge_id)`。
2. `_publish_item(db_factory, batch_id, item_id, challenge_id, docker, ctfd) -> tuple[str, str | None]` 回傳這一項最後的 `(status, note)`。下列檢查每一輪開一個新的 session：
   1. `challenge_id` 是 `None`，或 `challenge_repository.get` 找不到 → `("skipped", "deleted")`。
   2. `publish_run_repository.get_running(session, ch)` 有值（這一題正在單題發佈）→ 第 5 點。
   3. `_up_to_date(session, ch, ctfd)` → `("skipped", "up_to_date")`。
   4. `publish_service.start_run(session, ch.slug)` 成功就離開迴圈。`NotFound` → `("skipped", "deleted")`；`code == "publish_running"` 的 `Conflict`（單題發佈剛好搶先）→ 第 5 點；其他例外往外丟。
   5. 這一輪的 session 關閉之後才 `_wait()`，再回到第 1 點。`start_run` 丟出 `Conflict` 時還拿著 gate 鎖與題目的資料列鎖，帶著鎖等待會擋住清理、其他發佈，以及那個單題發佈寫回結果。

   離開迴圈後先 `set_run` 並 commit，再在同一個執行緒呼叫 `publish_service.run_publish(db_factory, run_id, slug, docker, ctfd)`，最後用 `publish_run_repository.get` 讀那筆 run：還在就回 `(run.status, None)`，已隨題目刪除就回 `("skipped", "deleted")`。
3. `_publish_item` 丟出任何 `Exception` 時，`logger.exception` 記下批次 id、項目與原因，結果當成 `("failed", "error")`。
4. `set_item` 寫入結果並 commit。

`_up_to_date(db, ch, ctfd) -> bool`：`challenge_service.status_of(ch, challenge_service.current_hash(db, ch))["publish"] == "published"`，而且 `ch.ctfd_id in ctfd.list_positions()`（前一個條件成立才讀 CTFd）。讀 CTFd 發生 `CtfdError` 就回 False，照樣發佈，讓發佈記錄寫出 CTFd 的錯誤。註解寫出原因：列表把 CTFd 上找不到的題目顯示成「CTFd 上找不到」，確認視窗也不算它。

`latest`：`publish_batch_repository.latest` 加 `items_of`，沒有批次時回 `None`。

- [ ] **Step 4: 確認測試通過**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`，再跑完整的 `sh <scratchpad>/vmtest.sh backend`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/publish_batch_service.py backend/app/services/errors.py backend/app/repositories/challenge_repository.py backend/tests/test_publish_batches.py
git commit -m "feat(publish): publish a batch of challenges one at a time on the server" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 3: 取消、api 重新啟動與清理互斥

**Files:**
- Modify: `backend/app/services/publish_batch_service.py`、`backend/app/repositories/publish_batch_repository.py`
- Modify: `backend/app/services/cleanup_service.py`（`refuse_if_publishing`）、`backend/app/main.py`（lifespan）
- Test: `backend/tests/test_publish_batches.py`

**Interfaces:**
- Consumes: Task 1 的 `get`、`get_for_update`、`end`、`set_item`；Task 2 的 `run_batch` 與 `_wait`。
- Produces:
  - `publish_batch_repository.cancel_waiting(db, batch_id: int) -> None`：該批次的 `waiting` 項目改成 `cancelled`。
  - `publish_batch_repository.interrupt_running(db) -> None`：`running` 批次裡 `running` 的項目改成 `failed`、note `interrupted`，`waiting` 的改成 `cancelled`，批次改成 `interrupted` 並設 `finished_at`。
  - `publish_batch_service.cancel(db: Session, batch_id: int) -> None`：`get_for_update`，找不到丟 `NotFound("bulk publish not found", code="publish_batch_not_found")`；批次是 `running` 才設 `cancel_requested = True` 並 `cancel_waiting`；最後一律 commit，放掉資料列鎖。
  - `publish_batch_service.interrupt_running(db: Session) -> None`：呼叫 repository 後 commit。
  - `cleanup_service.refuse_if_publishing(db)`：`publish_run_repository.any_running(db)` 或 `publish_batch_repository.any_running(db)` 時丟 `Conflict(BUSY, code="publish_running")`，`BUSY` 不改。

- [ ] **Step 1: 寫會失敗的測試**

檔頭補上 `from fastapi.testclient import TestClient`、`from app.main import app`、`from app.repositories import setting_repository`，再新增：

```python
class CancelDuringBuild(FakeDocker):
    """Cancels the batch from another session while its first build runs, and notes the statuses that left."""

    def __init__(self, batch_id):
        super().__init__()
        self.batch_id, self.seen = batch_id, None

    def build(self, context_dir, tag, log, secrets=None, proxy_env=None):
        if self.seen is None:
            with factory() as other:
                publish_batch_service.cancel(other, self.batch_id)
                self.seen = [i["status"] for i in publish_batch_service.latest(other)["items"]]
        super().build(context_dir, tag, log, secrets, proxy_env)


def test_cancel_marks_waiting_items_at_once_and_lets_the_running_one_finish(db):
    seed(db, "a", "b", "c")
    batch_id = publish_batch_service.create_batch(db, ["a", "b", "c"])
    docker = CancelDuringBuild(batch_id)
    publish_batch_service.run_batch(factory, batch_id, docker, FakeCtfd())
    assert docker.seen == ["running", "cancelled", "cancelled"]
    assert items(db) == [("a", "succeeded", None), ("b", "cancelled", None), ("c", "cancelled", None)]
    assert (latest(db)["status"], latest(db)["cancel_requested"]) == ("cancelled", True)


def test_cancel_while_waiting_for_a_single_publish(db, monkeypatch):
    seed(db, "a", "b")
    publish_service.start_run(db, "a")  # a single publish that never ends in this test
    batch_id = publish_batch_service.create_batch(db, ["a", "b"])
    waits = []

    def cancel_instead_of_waiting():
        waits.append(1)
        assert len(waits) < 5, "the wait loop ignores the cancel"
        with factory() as other:
            publish_batch_service.cancel(other, batch_id)

    monkeypatch.setattr(publish_batch_service, "_wait", cancel_instead_of_waiting)
    publish_batch_service.run_batch(factory, batch_id, FakeDocker(), FakeCtfd())
    assert items(db) == [("a", "cancelled", None), ("b", "cancelled", None)]
    assert latest(db)["status"] == "cancelled"


def test_cleanup_and_rebuild_refused_between_two_items(db):
    seed(db, "a")
    publish_batch_service.create_batch(db, ["a"])  # running with no publish run: the gap between two items
    with pytest.raises(Conflict) as e:
        cleanup_service.begin(db)  # the cleanup and the scenario rebuild both start here
    assert e.value.code == "publish_running"
    assert setting_repository.get(db, cleanup_service.MARK) is None
    with pytest.raises(Conflict):
        cleanup_service.refuse_if_publishing(db)  # the image list the Cleanup page loads first


def test_startup_interrupts_a_running_batch(db):
    seed(db, "a", "b")
    batch_id = publish_batch_service.create_batch(db, ["a", "b"])
    first = publish_batch_repository.next_waiting(db, batch_id)
    publish_batch_repository.set_item(db, first.id, "running")
    db.commit()
    with TestClient(app):
        pass
    assert items(db) == [("a", "failed", "interrupted"), ("b", "cancelled", None)]
    assert latest(db)["status"] == "interrupted"
```

| 測試 | 準備 | 斷言 |
|---|---|---|
| `test_cancel_during_the_last_item_still_ends_cancelled` | 建立 `["a"]`，以 `CancelDuringBuild(batch_id)` 執行 | `[("a", "succeeded", None)]`、批次 `cancelled` |
| `test_cancel_after_the_end_changes_nothing` | `run(db, ["a"])` 後 `cancel(db, batch_id)`，再 `cancel(db, batch_id + 1)` | 批次仍是 `finished`、`cancel_requested` 為 False；第二次是 `NotFound`、`code == "publish_batch_not_found"` |

- [ ] **Step 2: 確認測試失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`
Expected: 新測試 FAIL（`cancel` 不存在、清理沒有拒絕、啟動後批次仍是 `running`）。

- [ ] **Step 3: 實作**

- repository 與 service 照 Interfaces 新增。
- `run_batch` 改兩處：`_claim_next` 沒有等待中的項目時，`cancel_requested` 為真就以 `cancelled` 結束，否則 `finished`；`_publish_item` 的第 5 點在 `_wait()` 之前用 `publish_batch_repository.get` 看批次，`cancel_requested` 為真就回 `("cancelled", None)`。
- `main.py` 的 lifespan 在 `publish_service.fail_interrupted(db)` 之後呼叫 `publish_batch_service.interrupt_running(db)`，不自動續跑。
- `refuse_if_publishing` 照 Interfaces 修改，`begin`、`_steps` 與清理前的映像檔清單因此都會拒絕。

- [ ] **Step 4: 確認測試通過**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`，再跑完整的 `sh <scratchpad>/vmtest.sh backend`
Expected: 全部 PASS，`test_cleanup.py` 與 `test_scenarios.py` 不需要修改。

- [ ] **Step 5: Commit**

```bash
git add backend/app backend/tests/test_publish_batches.py
git commit -m "feat(publish): cancel a bulk publish, interrupt it on restart and refuse cleanup meanwhile" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 4: API 路由

**Files:**
- Create: `backend/app/schemas/publish_batch_schema.py`
- Modify: `backend/app/api/routes/publish.py`
- Test: `backend/tests/test_publish_batches.py`

**Interfaces:**
- Consumes: Task 2 與 Task 3 的 `create_batch`、`run_batch`、`latest`、`cancel`。
- Produces:
  - `publish_batch_schema.PublishBatchBody`：`model_config = ConfigDict(extra="forbid")`，`slugs: list[str] = Field(min_length=1, max_length=2000)`。
  - `publish.py` 新增 `create_batch`（`POST /publish-batches`，相依的元件（`Depends`）與單題發佈相同，`tasks.add_task(publish_batch_service.run_batch, lambda: Session(get_engine()), batch_id, docker, ctfd)`）、`latest_batch`（`GET /publish-batches/latest`）、`cancel_batch`（`POST /publish-batches/{batch_id}/cancel`，`batch_id: int`）。回應照 Global Constraints。

- [ ] **Step 1: 寫會失敗的測試**

檔頭補上 `from test_auth import admin_env  # noqa: F401  (fixture reused)`，`test_publish` 的匯入加上 `api`（同樣標 `# noqa: F401`，沿用它登入並換成假 docker 與 CTFd 的 fixture）：

```python
def make(api, *slugs):
    for slug in slugs:
        api.post("/challenges", json={"slug": slug, "template": "php", "name": slug.upper()})


def test_batch_routes_need_a_session(client):
    assert client.post("/publish-batches", json={"slugs": ["a"]}).status_code == 401
    assert client.get("/publish-batches/latest").status_code == 401
    assert client.post("/publish-batches/1/cancel").status_code == 401


def test_latest_is_null_before_any_batch(api):
    r = api.get("/publish-batches/latest")
    assert r.status_code == 200 and r.json() is None


def test_post_runs_the_batch(api):
    make(api, "a", "b")
    r = api.post("/publish-batches", json={"slugs": ["b", "a"]})
    assert r.status_code == 200
    batch = api.get("/publish-batches/latest").json()
    assert batch["id"] == r.json()["batch_id"] and batch["status"] == "finished"
    assert [(i["slug"], i["name"], i["status"]) for i in batch["items"]] == [("b", "B", "succeeded"), ("a", "A", "succeeded")]
    assert api.get(f"/publish-runs/{batch['items'][0]['run_id']}").json()["status"] == "succeeded"


@pytest.mark.parametrize("body", [{}, {"slugs": []}, {"slugs": "a"}, {"slugs": [1]}, {"slugs": ["a"] * 2001},
                                  {"slugs": ["a"], "extra": 1}])
def test_post_rejects_a_bad_body(api, body):
    make(api, "a")
    assert api.post("/publish-batches", json=body).status_code == 422
    assert api.get("/publish-batches/latest").json() is None
```

| 測試 | 準備 | 斷言 |
|---|---|---|
| `test_post_with_a_deleted_challenge_starts_nothing` | `make(api, "a")`，POST `{"slugs": ["a", "gone"]}` | 400、`code == "unknown_challenge"`、`latest` 仍是 `null` |
| `test_post_conflicts(api, db)` | 先 `cleanup_service.begin(db)` 再 POST；`cleanup_service.end(db)` 後 `publish_batch_service.create_batch(db, ["a"])`（不執行）再 POST | 依序是 409 `cleanup_running` 與 409 `batch_running` |
| `test_cancel_route(api, db)` | `create_batch(db, ["a"])` 後 POST `/publish-batches/{id}/cancel`，再對 `id + 1` 與 `x` 各送一次 | 第一次回 `{"ok": True}`，`latest` 的 `cancel_requested` 為 True、項目 `cancelled`；`id + 1` 回 404 `publish_batch_not_found`；`x` 回 422 |

- [ ] **Step 2: 確認測試失敗**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`
Expected: 新測試 FAIL，路由回 404（`test_batch_routes_need_a_session` 也是 404 而不是 401）。

- [ ] **Step 3: 實作 schema 與三個路由**

照 Interfaces 寫，路由只呼叫 service，以 `from app.schemas import publish_batch_schema`、`from app.services import publish_batch_service, publish_service` 匯入。

- [ ] **Step 4: 確認測試通過**

Run: `sh <scratchpad>/vmtest.sh backend -k batch`，再跑完整的 `sh <scratchpad>/vmtest.sh backend`
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add backend/app/schemas/publish_batch_schema.py backend/app/api/routes/publish.py backend/tests/test_publish_batches.py
git commit -m "feat(publish): bulk publish API" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 5: 前端的轉送路由、型別、輪詢與勾選邏輯

**Files:**
- Create: `frontend/app/api/publish-batches/route.ts`（POST）
- Create: `frontend/app/api/publish-batches/latest/route.ts`（GET）
- Create: `frontend/app/api/publish-batches/[id]/cancel/route.ts`（POST）
- Create: `frontend/lib/batch.ts`、`frontend/lib/batch.test.ts`
- Modify: `frontend/lib/api.ts`（型別）、`frontend/lib/use-polled-run.ts`

**Interfaces:**
- Consumes: Task 4 的三個 API。
- Produces:
  - 轉送路由照 `challenges/[slug]/publish/route.ts` 與 `publish-runs/[id]/route.ts` 的寫法：POST 用 `forwardInit(req)`，GET 用 `forwardInit()`，`[id]` 先過 `badSegment`，id 以 `encodeURIComponent` 放進路徑。
  - `api.ts`：
    ```ts
    export type BatchItem = {
      slug: string;
      name: string;
      status: "waiting" | "running" | "succeeded" | "failed" | "skipped" | "cancelled";
      note: "up_to_date" | "deleted" | "interrupted" | "error" | null;
      run_id: number | null;
    };
    export type Batch = { id: number; status: "running" | "finished" | "cancelled" | "interrupted"; cancel_requested: boolean; items: BatchItem[] };
    ```
  - `usePolledRun<T extends { status: string }>(path: string | null, nonce = 0, interval = 1000)`：每 `interval` ms 查一次；回應是 `null`（還沒有任何批次）時，`run` 設為 `null` 並停止查詢，不算錯誤。既有的兩個呼叫端不必改。
  - `frontend/lib/batch.ts`（只用 `import type` 匯入 `./api.ts` 與 `./order.ts`，node 測試才載得到）：
    - `toggle(selected: ReadonlySet<string>, slug: string): Set<string>`：回傳新的 Set。
    - `toggleAll(shown: Summary[], selected: ReadonlySet<string>): Set<string>`：顯示中的題目都已勾選時回傳空的 Set，否則回傳剛好是顯示中題目的 Set。
    - `chosen(groups: Group[], selected: ReadonlySet<string>): Summary[]`：畫面順序（`groups` 依序攤平）中已勾選的題目，沒顯示的 slug 不算。
    - `skipCount(items: Summary[]): number`：`publish === "published"` 而且不是 `ctfd_missing` 的題數。

- [ ] **Step 1: 寫會失敗的測試**

`frontend/lib/batch.test.ts`，寫法比照 `order.test.ts`：

```ts
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Summary } from "./api.ts";
import { chosen, skipCount, toggle, toggleAll } from "./batch.ts";
import { groupByCategory } from "./order.ts";

const item = (slug: string, category = "web", publish: Summary["publish"] = "draft", ctfd_missing = false): Summary => ({
  slug, name: slug.toUpperCase(), category, publish, scenario: "single", sync: "never", updated_at: "", position: 0,
  ctfd_id: publish === "draft" ? null : 1, ctfd_missing, template: null, services: 1, value: 10,
});

test("toggle adds or removes one challenge and leaves the given set alone", () => {
  const before = new Set(["a"]);
  assert.deepEqual([...toggle(before, "b")], ["a", "b"]);
  assert.deepEqual([...toggle(before, "a")], []);
  assert.deepEqual([...before], ["a"]);
});

test("toggleAll selects exactly the shown challenges, or clears them when all are selected", () => {
  const shown = [item("a"), item("b")];
  assert.deepEqual([...toggleAll(shown, new Set(["hidden"]))], ["a", "b"]);
  assert.deepEqual([...toggleAll(shown, new Set(["a"]))], ["a", "b"]);
  assert.deepEqual([...toggleAll(shown, new Set(["a", "b"]))], []);
  assert.deepEqual([...toggleAll([], new Set())], []);
});

test("chosen keeps the screen order and ignores selected challenges that are not shown", () => {
  const groups = groupByCategory([item("a", "web"), item("x", "pwn"), item("b", "web")]);
  assert.deepEqual(chosen(groups, new Set(["x", "b", "a", "gone"])).map((i) => i.slug), ["a", "b", "x"]);
});

test("skipCount counts published challenges that still exist on CTFd", () => {
  const items = [item("p", "web", "published"), item("m", "web", "modified"), item("d"), item("g", "web", "published", true)];
  assert.equal(skipCount(items), 1);
});
```

- [ ] **Step 2: 確認測試失敗**

Run: `sh <scratchpad>/vmtest.sh frontend`
Expected: build 失敗，找不到 `./batch.ts`。

- [ ] **Step 3: 實作**

照 Interfaces 寫型別、`batch.ts`、三個轉送路由與 `usePolledRun` 的修改，hook 開頭的註解改成說明 `interval` 與 `null` 回應。

- [ ] **Step 4: 確認測試通過**

Run: `sh <scratchpad>/vmtest.sh frontend`
Expected: `docker build rc=0`（typecheck、node 測試與 next build 都通過）。

- [ ] **Step 5: Commit**

```bash
git add frontend/app/api/publish-batches frontend/lib
git commit -m "feat(web): bulk publish routes and selection logic" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 6: 題目列表的勾選、確認視窗與進度區塊

**Files:**
- Create: `frontend/components/challenges/batch.tsx`
- Modify: `frontend/app/page.tsx`、`frontend/components/challenges/challenge-list.tsx`、`frontend/components/challenges/challenge-cards.tsx`、`frontend/app/globals.css`
- Modify: `frontend/lib/batch.ts`、`frontend/lib/batch.test.ts`、`frontend/messages/en.json`、`frontend/messages/zh-TW.json`

**Interfaces:**
- Consumes: Task 5 的型別、`usePolledRun`、`toggle`、`toggleAll`、`chosen`、`skipCount`；Task 4 的 API 與既有的 `GET /publish-runs/{id}`。
- Produces:
  - `progress(batch: Batch): { current: BatchItem | undefined; number: number; settled: number; counts: Record<BatchItem["status"], number> }`（`frontend/lib/batch.ts`）：`current` 是 `running` 的項目，沒有的話是第一個 `waiting`；`number` 是它的序號（從 1 起，沒有時為 0）；`settled` 是不在 `waiting`、`running` 的題數。
  - `ViewProps` 加上 `selected: ReadonlySet<string>` 與 `onToggle: (slug: string) => void`。
  - `BatchPanel({ batch, onCancel, onDismiss }: { batch: Batch; onCancel: () => void; onDismiss: () => void })`、`BatchDialog({ items, onClose, onStarted }: { items: Summary[]; onClose: () => void; onStarted: () => void })`（`frontend/components/challenges/batch.tsx`）。

- [ ] **Step 1: 寫會失敗的測試**

`batch.test.ts` 的 `import type` 補上 `Batch`、`BatchItem`，`./batch.ts` 的匯入補上 `progress`，再加上：

```ts
const batchOf = (...statuses: BatchItem["status"][]): Batch => ({
  id: 1, status: "running", cancel_requested: false,
  items: statuses.map((status, i) => ({ slug: `c${i}`, name: `C${i}`, status, note: null, run_id: null })),
});

test("progress names the challenge being published and counts each status", () => {
  const p = progress(batchOf("succeeded", "skipped", "running", "waiting"));
  assert.equal(p.current?.slug, "c2");
  assert.equal(p.number, 3);
  assert.equal(p.settled, 2);
  assert.deepEqual(p.counts, { waiting: 1, running: 1, succeeded: 1, failed: 0, skipped: 1, cancelled: 0 });
});

test("between two challenges the next waiting one is current", () => {
  const p = progress(batchOf("failed", "waiting", "waiting"));
  assert.equal(p.current?.slug, "c1");
  assert.equal(p.number, 2);
});

test("an ended batch has no current challenge", () => {
  const p = progress({ ...batchOf("succeeded", "cancelled"), status: "cancelled" });
  assert.equal(p.current, undefined);
  assert.equal(p.number, 0);
  assert.equal(p.settled, 2);
});
```

- [ ] **Step 2: 確認測試失敗**

Run: `sh <scratchpad>/vmtest.sh frontend`
Expected: build 失敗，`progress` 沒有匯出。

- [ ] **Step 3: 實作**

- `progress` 照 Interfaces。
- 列表與卡片：表格最前面加一欄勾選框（表頭那格只放 `.sr` 的 `t("colSelect")`），卡片的勾選框放在 `.hd` 最前面。兩者都是 `<input type="checkbox">`，`checked={selected.has(c.slug)}`，`onChange` 呼叫 `onToggle(c.slug)`，`aria-label` 用 `t("select", { name: c.name })`。
- `globals.css`：`.ctable .thead, .ctable .tr` 的 `grid-template-columns` 最前面加一個 `20px`，`.ctable` 的 `min-width` 改成 `910px`。其他樣式沿用 `.notice`、`.row`、`.dialog`、`.log`，五個主題都要看得清楚。
- `batch.tsx`：
  - `BatchPanel`：進行中顯示 `running`（`n` 是 `progress` 的 `number`，`total` 是題數，`name` 是 `current` 的名稱）與「取消剩下的題目」，`cancel_requested` 為真時按鈕停用並顯示 `cancelRequested`。結束後依批次狀態以 `finished`、`cancelled` 或 `interrupted` 為標題，下面是 `counts` 與「關閉」。兩種情況都有一個 `<details>`（`details`），逐題列出名稱、`status.<status>`，有 note 時加上 `note.<note>`；`failed` 而且有 `run_id` 的項目放一個 `RunLog`。
  - `RunLog`（只在這個檔案用）：`<details>`，第一次展開時以 `api` 查一次 `GET /publish-runs/{runId}`，記錄放在 `<pre className="log">`，錯誤用 `useErrorText` 顯示。
  - `BatchDialog`：寫法同 `page.tsx` 的 `DeleteDialog`（掛載時 `showModal`，送出中不能按 Esc 關閉）。內容是 `confirmTitle`、`k = skipCount(items)` 大於 0 時的 `confirmSkip` 與 `confirmBody`，按鈕是「取消」與「發佈」，送出中顯示 `starting`。送出時 `POST /publish-batches`，body 用 `jsonInit("POST", { slugs: items.map((i) => i.slug) })`，成功呼叫 `onStarted()`，失敗時以 `errorText` 把錯誤留在視窗裡。
  - 名稱、slug 與記錄都以文字呈現，不用 `dangerouslySetInnerHTML`。
- `page.tsx`：
  - 新的 state：`selected`（`Set<string>`）、`confirming`、`batchNonce`、`dismissed`（`number | null`，在掛載的 effect 裡讀 `localStorage` 的 `batchDismissed`，寫法同 `listView`，包在 try 裡）。
  - `const { run: batch, error: batchError } = usePolledRun<Batch>("/publish-batches/latest", batchNonce, 2000);`
  - `const picked = chosen(groups, selected);`，搜尋框與兩個篩選下拉選單的 `onChange` 也清空 `selected`。
  - 工具列加「全選」勾選框：`checked` 為 `visible.length > 0 && picked.length === visible.length`，`onChange` 設成 `toggleAll(visible, selected)`，沒有顯示的題目時停用。
  - `picked.length > 0` 時，工具列下面出現操作列：`batch.selected`、「發佈選取的題目」與「取消選取」。批次 `running` 時發佈按鈕停用並顯示 `busyBatch`，`ctfdOk` 為 false 時停用並顯示 `busyCtfd`。按下後開 `BatchDialog`，`onStarted` 關掉視窗、清空 `selected`、`batchNonce` 加 1。
  - 列表面板上方：`batch` 存在，而且是 `running` 或 `batch.id !== dismissed` 時顯示 `BatchPanel`；`batchError` 以 `notice error` 顯示。`onCancel` 送 `POST /publish-batches/{id}/cancel` 後 `batchNonce` 加 1，失敗時寫進既有的 `error`。`onDismiss` 設定 `dismissed` 並寫入 `localStorage`（包在 try 裡）。
  - 每一題結束後重新載入列表：key 為 `` `${batch.id}:${progress(batch).settled}` ``（沒有批次時是空字串），用 `useRef` 記住上一次的 key，從非空的值變成另一個值時呼叫 `load(true)`，所以第一次查到批次時不重新載入。
  - 拖曳排序的 `locked` 不變。
- 訊息：`list` 區塊的三個鍵加在 `cancel` 之前，`batch` 是新的頂層區塊，錯誤碼加在 `errors` 的 `publish_run_not_found` 之後：

| 鍵 | en | zh-TW |
|---|---|---|
| `list.colSelect` | Select | 選取 |
| `list.select` | Select {name} | 選取 {name} |
| `list.selectAll` | Select all | 全選 |
| `batch.selected` | {n} selected | 已選 {n} 題 |
| `batch.publish` | Publish selected | 發佈選取的題目 |
| `batch.clear` | Clear selection | 取消選取 |
| `batch.busyBatch` | A bulk publish is running. | 批次發佈進行中。 |
| `batch.busyCtfd` | CTFd is unreachable. | 目前連不上 CTFd。 |
| `batch.confirmTitle` | {n, plural, one {Publish # challenge?} other {Publish # challenges?}} | 要發佈 {n} 題嗎？ |
| `batch.confirmSkip` | {k, plural, one {# of them is published without changes and will be skipped.} other {# of them are published without changes and will be skipped.}} | 其中 {k} 題已發佈且沒有修改，會略過。 |
| `batch.confirmBody` | They are published one at a time, in the order shown, and publishing goes on after you close this page. | 會依畫面上的順序一次發佈一題，關掉這個頁面也會繼續。 |
| `batch.start` | Publish | 發佈 |
| `batch.starting` | Starting… | 開始中… |
| `batch.cancel` | Cancel | 取消 |
| `batch.running` | Publishing {n}/{total}: {name} | 發佈中 {n}/{total}：{name} |
| `batch.cancelRest` | Cancel the rest | 取消剩下的題目 |
| `batch.cancelRequested` | Cancel requested. It stops once the challenge being published is done. | 已要求取消，正在發佈的這題完成後就會停止。 |
| `batch.finished` | Bulk publish finished | 批次發佈完成 |
| `batch.cancelled` | Bulk publish cancelled | 批次發佈已取消 |
| `batch.interrupted` | The api restarted, so the bulk publish stopped. Select the challenges again to publish them. | api 重新啟動，批次發佈已中斷，請重新勾選後再發佈。 |
| `batch.counts` | {succeeded} succeeded · {failed} failed · {skipped} skipped · {cancelled} cancelled | 成功 {succeeded} 題 · 失敗 {failed} 題 · 略過 {skipped} 題 · 取消 {cancelled} 題 |
| `batch.details` | Each challenge | 各題狀態 |
| `batch.dismiss` | Close | 關閉 |
| `batch.log` | Publish log | 發佈記錄 |
| `batch.status.waiting` | Waiting | 等待中 |
| `batch.status.running` | Publishing | 發佈中 |
| `batch.status.succeeded` | Succeeded | 成功 |
| `batch.status.failed` | Failed | 失敗 |
| `batch.status.skipped` | Skipped | 略過 |
| `batch.status.cancelled` | Cancelled | 已取消 |
| `batch.note.up_to_date` | already up to date | 已是最新 |
| `batch.note.deleted` | challenge deleted | 題目已刪除 |
| `batch.note.interrupted` | interrupted | 中斷 |
| `batch.note.error` | unexpected error, see the api log | 發生非預期的錯誤，請查看 api 的記錄 |
| `errors.batch_running` | A bulk publish is already running. Wait for it to finish. | 已經有批次發佈正在進行，請等它結束。 |
| `errors.unknown_challenge` | Some selected challenges no longer exist. Reload the list and select again. | 有選取的題目已經不存在，請重新載入列表後再選一次。 |
| `errors.publish_batch_not_found` | Bulk publish not found. | 找不到這個批次發佈。 |

- [ ] **Step 4: 確認測試通過**

Run: `sh <scratchpad>/vmtest.sh frontend`
Expected: `docker build rc=0`，`messages.test.ts` 的兩個測試也通過。畫面行為由 Task 9 驗收。

- [ ] **Step 5: Commit**

```bash
git add frontend/
git commit -m "feat(web): select challenges on the list and publish them in one batch" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 7: e2e 測試

**Files:**
- Modify: `tests/e2e/conftest.py`（`wait_batch`）
- Modify: `tests/e2e/test_webapp.py`（兩個測試，`conftest` 的匯入補上 `wait_batch`）

**Interfaces:**
- Consumes: 經 BFF 的 `/api/publish-batches`、`/api/publish-batches/latest`、`/api/publish-batches/{id}/cancel`。
- Produces: `wait_batch(web, batch_id, ready=lambda batch: batch["status"] != "running", timeout=PUBLISH_TIMEOUT * 3) -> dict`。

- [ ] **Step 1: 寫測試**

`conftest.py`，放在 `publish` 之後：

```python
def wait_batch(web, batch_id, ready=lambda batch: batch["status"] != "running", timeout=PUBLISH_TIMEOUT * 3):
    """Poll the latest bulk publish, which must be batch_id, until ready(batch); return it."""
    deadline = time.time() + timeout
    while True:
        batch = check(web.get(f"{WEB}/api/publish-batches/latest"))
        assert batch and batch["id"] == batch_id, f"latest bulk publish is {batch}, expected {batch_id}"
        if ready(batch):
            return batch
        assert time.time() < deadline, f"bulk publish {batch_id} not ready: {batch}"
        time.sleep(1)
```

`test_webapp.py`，放在 `test_publish_failure_keeps_ctfd` 之後：

```python
def start_batch(web, slugs):
    return check(web.post(f"{WEB}/api/publish-batches", json={"slugs": slugs}))["batch_id"]


def test_bulk_publish_order_and_results(web, admin, new_challenge):
    same, broken, fresh = new_challenge("php"), new_challenge("php"), new_challenge("php")
    published(web, admin, same)  # published and unchanged: skipped
    put_file(web, broken, DOCKERFILE, "FROM scratch\nRUN false\n")
    batch = wait_batch(web, start_batch(web, [broken, same, fresh]))
    assert batch["status"] == "finished"
    assert [(i["slug"], i["status"], i["note"]) for i in batch["items"]] == [
        (broken, "failed", None), (same, "skipped", "up_to_date"), (fresh, "succeeded", None)]
    runs = [i["run_id"] for i in batch["items"]]
    assert runs[1] is None and runs[0] < runs[2]  # one at a time, in the order sent
    assert "false" in check(web.get(f"{WEB}/api/publish-runs/{runs[0]}"))["log"]
    assert ctfd_challenge(admin, fresh)["id"]
    publish_status = {i["slug"]: i["publish"] for i in check(web.get(f"{WEB}/api/challenges"))["items"]}
    assert (publish_status[broken], publish_status[same], publish_status[fresh]) == ("draft", "published", "published")


def test_bulk_publish_cancel(web, new_challenge):
    slow, second, third = new_challenge("php"), new_challenge("php"), new_challenge("php")
    r = web.get(f"{WEB}/api/challenges/{slow}/files/{DOCKERFILE}")
    assert r.ok, r.text[:200]
    put_file(web, slow, DOCKERFILE, r.text.rstrip("\n") + "\nRUN sleep 15\n")  # time to cancel while it builds
    batch_id = start_batch(web, [slow, second, third])
    wait_batch(web, batch_id, lambda batch: batch["items"][0]["status"] == "running")
    assert check(web.post(f"{WEB}/api/publish-batches/{batch_id}/cancel")) == {"ok": True}
    batch = wait_batch(web, batch_id)
    assert batch["status"] == "cancelled" and batch["cancel_requested"] is True
    assert [i["status"] for i in batch["items"]] == ["succeeded", "cancelled", "cancelled"]
```

- [ ] **Step 2: 語法檢查**

Run: `python -m py_compile tests/e2e/conftest.py tests/e2e/test_webapp.py`
Expected: 沒有輸出。兩個測試由 controller 在 Task 9 原地安裝後執行。

- [ ] **Step 3: Commit**

```bash
git add tests/e2e/conftest.py tests/e2e/test_webapp.py
git commit -m "test(e2e): bulk publish order, results and cancel" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 8: 文件（中英文）

**Files:**
- Modify: `docs/en/authoring.md`、`docs/zh-TW/authoring.md`（The challenge list／題目列表）
- Modify: `docs/en/release.md`、`docs/zh-TW/release.md`（Run the cleanup／執行清理）

- [ ] **Step 1: 改寫**

- authoring.md 的題目列表一節，在「Order／順序」那組項目之後新增一組「Publish several at once／一次發佈多題」，不加新的標題，內容依序是：
  - 表格與資訊卡都有勾選框；「Select all／全選」只勾選目前篩選與搜尋後顯示的題目，改變篩選或搜尋時清除所有勾選。
  - 「Publish selected／發佈選取的題目」會先跳出確認視窗，顯示要發佈幾題、其中幾題已發佈且沒有修改而會略過。是否略過在輪到該題時才決定，所以排隊期間修改的題目會照樣發佈；CTFd 上找不到的題目不會略過。
  - 伺服器依畫面上的順序一次發佈一題，某一題失敗就繼續下一題。可以關掉瀏覽器，進度顯示在列表上方。
  - 「Cancel the rest／取消剩下的題目」取消還沒開始的題目，正在發佈的那題會跑完，批次以取消結束。
  - 結束後成功、失敗、略過與取消的題數一直顯示，直到按「Close／關閉」（記在這個瀏覽器）；失敗的題目在那裡展開就能看發佈記錄。
  - 同一時間只能有一個批次。批次進行中，編輯頁的單題發佈照常可用，所以可能同時有兩個建置；還在等待的題目可以刪除，輪到時略過；CTFd 連不上時不能發佈。
  - 批次進行中，即使在兩題之間，清理與重建 scenario 都會被拒絕。
  - api 重新啟動（例如重新開機或重新安裝）時，正在發佈的題目標成失敗（中斷），其餘取消，不會自動續跑，要重新勾選再發佈。
- release.md 的執行清理一節補一段：有題目正在發佈，或批次發佈還在進行時（即使正在兩題之間），清理與重建 scenario 都會被拒絕，請等它結束，或在題目列表取消剩下的題目。
- 按鈕名稱與 Task 6 的訊息完全相同，zh-TW 用台灣用語。

- [ ] **Step 2: 檢查**

Run: `python tests/docs-check.py`，以及對兩個改到的 zh-TW 檔案執行 `python <zh-tw-writing>/scripts/check_zh.py <file>`（controller 提供腳本路徑）
Expected: `docs check: OK`，改到的段落沒有新的用語、標點或 AI 腔提醒。

- [ ] **Step 3: Commit**

```bash
git add docs/en docs/zh-TW
git commit -m "docs: publish several challenges at once from the list" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 9: VM 驗收（controller 執行）

- [ ] 在 VM 上原地升級（只有 controller 執行 `install.sh`），確認沒有重新產生密碼，在 api container 裡執行 `alembic current` 的結果是 `0003 (head)`。
- [ ] 還沒跑過任何批次時打開題目列表：沒有進度區塊、沒有錯誤訊息，Network 裡 `GET /api/publish-batches/latest` 只出現一次。
- [ ] 完整 e2e（含 Task 7 的兩個測試）：`test_multi_template_publish` 要求等候上限大於 0，而使用者把 VM 設成 0，所以跑之前暫時改成 30，跑完改回 0。
- [ ] 準備四題 php 示範題目：一題先單題發佈、一題的 Dockerfile 改成 `FROM scratch` 加 `RUN false`、一題在 Dockerfile 最後加 `RUN sleep 30`（留出操作的時間）、一題保持草稿。
- [ ] 用 Playwright 檢查（zh-TW 與 en 各看一次文字）：表格與資訊卡都能勾選，切換檢視時勾選保留；有搜尋字時「全選」只勾到顯示的題目，改搜尋字或篩選後勾選全部清除；操作列顯示已選題數，「取消選取」會清掉。
- [ ] 勾選四題發佈：確認視窗是「要發佈 4 題嗎？」加上「其中 1 題已發佈且沒有修改，會略過。」，開始後勾選清空，進度區塊顯示「發佈中 n/4：名稱」；這時再勾選任一題，操作列的發佈按鈕停用並顯示「批次發佈進行中。」。
- [ ] 慢的那題進行中時關閉分頁再重新開啟：進度仍在，每 2 秒查詢一次，每一題結束後列表的發佈狀態自動更新。同時打開清理頁：映像檔清單與重建 scenario 都被拒絕，訊息與「有題目正在發佈」時相同。
- [ ] 結束後顯示各狀態的題數，失敗的題目展開看得到 docker 的錯誤；按「關閉」後重新整理仍不顯示，下一個批次又會出現。
- [ ] 下面兩項每次開始前，先改一下慢的那題（例如 `sleep` 的秒數），否則它已發佈且沒有修改，會被略過。
- [ ] 取消：勾選慢的那題與畫面上排在它後面的題目發佈，慢的那題進行中按「取消剩下的題目」，其餘題目立刻變成已取消，慢的那題跑完後批次顯示已取消。
- [ ] api 重新啟動：同樣勾選後發佈，慢的那題進行中時重新啟動 api container，重新整理後批次顯示中斷，那題是失敗（中斷），其餘取消，沒有自動續跑。
- [ ] 重拍 `docs/images/{en,zh-TW}/challenge-list.png`，條件同 `2026-12-07-flag-prefix.md` 的 Task 5（1280×800、預設主題、真實 IP 換成 `192.168.56.20` 並斷言已不含真實 IP、每張約 100 KB 以內），畫面要看得到勾選框。Commit `docs: retake the challenge list screenshots with bulk publish`，最後一行加上 `Co-Authored-By`。
- [ ] 還原：刪除示範題目，等候上限改回 0，確認沒有執行中的批次。

### Task 10: 資安檢查（controller 執行）

- [ ] 在最終審查與修正之後、開 PR 之前做資安檢查，範圍照使用者的要求：
  - 三個新 API 都在 `require_session` 之後，BFF 路由經過 `proxy.ts` 的 guard（Origin 與 session），`[id]` 先過 `badSegment`。
  - 輸入：slug 清單的型別、1 到 2000 的上限、重複、不存在的 slug（錯誤不回傳 slug）、1 MiB 的請求上限。
  - 競態：執行函式與清理、重建 scenario（gate 鎖，包括兩題之間）、單題發佈（等待與 `publish_running`，等待時不拿著鎖）、刪除題目（等待中、輪到時、發佈中）、取消（批次資料列鎖），以及兩個同時建立的批次。
  - api 重新啟動：`fail_interrupted` 與 `interrupt_running` 的順序，沒有批次會卡在 `running`。
  - 前端：題目名稱、slug 與發佈記錄都以文字呈現，沒有 XSS；`localStorage` 只存批次 id。
  - 每一題仍經過 `start_run` 與 `run_publish`：secret、proxy 處理與記錄遮蔽不變，非預期錯誤的原文不進資料庫與畫面。
- [ ] 發現的問題各自先寫出重現的測試，再修正，最後重跑受影響的檢查。
