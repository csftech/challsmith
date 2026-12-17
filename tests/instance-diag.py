#!/usr/bin/env python3
"""challsmith instance 啟動診斷。不會印出任何密碼或 flag。

在 challsmith 的 VM 上執行：
    sudo python3 instance-diag.py          會列出題目讓你選（直接按 Enter 跳過自我測試）
    sudo python3 instance-diag.py 225      用 CTFd 題目 ID 225 做自我測試

依序做四件事：
  1. 檢查 CTFd、chall-manager container、代理伺服器設定與系統資源
  2. 分析最近一天的 instance 啟動記錄
  3. 用臨時帳號實際啟動一個 instance 再刪掉（自我測試，臨時帳號事後也會刪除）
  4. 請你在瀏覽器按一次啟動，從伺服器這一端看那一次發生了什麼
最後印出幾個代碼，回來告訴我代碼和秒數就好。
"""
import http.cookiejar
import ipaddress
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone

CTFD = "http://127.0.0.1:8000"
ENV_FILE = "/opt/challsmith/challsmith.env"
WAIT_FILE = "/etc/challsmith/net/wait-timeout"
CTFD_CONTAINER = "challsmith-ctfd-1"
CM_CONTAINER = "challsmith-chall-manager-1"
INSTANCE_API = "/api/v1/plugins/ctfd-chall-manager/instance"
SLOW = 30       # seconds; a slower instance start is reported
WATCH = 300     # seconds to wait for the click in the browser
FOLLOW_UP = 5   # seconds; after a successful start the page asks for the link at once
SCAN = 900      # seconds; how far after a start request its result is looked for in the log
PROXY_KEYS = ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")
NONCE = re.compile(r"csrfNonce': \"([0-9a-f]+)\"")
STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z ?(.*)$")
# the plugin's own log lines (ctfd-chall-manager v0.10.1, api/instance.py)
REQUESTED = re.compile(r"user (\S+) request instance creation of challenge (\d+)")
CREATED = re.compile(r"instance for challenge_id: (\d+), source_id: (\S+) created successfully")
ASKED = re.compile(r"user (\S+) request GET on challenge (\d+)")
CM_RESULTS = {"AlreadyExists": "已經有 instance", "DeadlineExceeded": "逾時", "Internal": "內部錯誤",
              "Unavailable": "暫時無法使用", "NotFound": "找不到題目", "Canceled": "被中途取消",
              "ResourceExhausted": "資源不足", "InvalidArgument": "參數錯誤", "Unknown": "未知錯誤"}
HINTS = {
    "W1": "下一步可以試：把 VM 的 IP 加進瀏覽器代理伺服器的例外清單，或換一台不經代理的電腦再測",
    "X1": "下一步可以試：把 VM 的 IP 加進瀏覽器代理伺服器的例外清單",
    "W2": "下一步可以試：用無痕視窗再測一次（無痕視窗預設不載入擴充功能）",
    "B1": "下一步可以試：用無痕視窗再測一次，或換另一種瀏覽器",
    "W3": "下一步可以試：用無痕視窗再測一次，並留意 Console 的紅字",
}

problems = []   # (code, text), in the order found
numbers = []    # short "<label> N 秒" notes for the line to remember
names = {}      # CTFd user id -> name


# ---------- output ----------

def section(title):
    print(f"\n== {title} ==", flush=True)


def good(text):
    print(f"  正常    {text}", flush=True)


def note(text):
    print(f"  說明    {text}", flush=True)


def bad(code, text):
    problems.append((code, text))
    print(f"  問題 {code} {text}", flush=True)


def clock(t):
    return time.strftime("%m-%d %H:%M:%S", time.localtime(t))


def ask(prompt, lower=True):
    """One line typed by the person running this; empty when nothing can be read."""
    try:
        answer = input(f"  >> {prompt}").strip()
    except EOFError:
        print()
        return ""
    return answer.lower() if lower else answer


# ---------- docker ----------

def run(*cmd, timeout=120):
    """(exit code, stdout and stderr together) of a command."""
    try:
        # stdin stays with this script: the answers typed for its questions must not reach a child
        done = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def inspect(container, template):
    code, out = run("docker", "inspect", "-f", template, container)
    return out.strip() if code == 0 else None


def inspect_json(container, template, empty):
    """A JSON value from docker inspect, or `empty` when there is none."""
    try:
        value = json.loads(inspect(container, template) or "null")
    except ValueError:
        return empty
    return value if isinstance(value, type(empty)) else empty


def stamp_time(match):
    """Unix time of a matched Docker timestamp such as 2026-12-12T11:24:50.131036236Z."""
    whole = datetime.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    fraction = float("0." + match.group(2)[:6]) if match.group(2) else 0.0
    return whole.timestamp() + fraction


def docker_time(text):
    match = STAMP.match(text)
    return stamp_time(match) if match else None


def container_env(container):
    env = {}
    for pair in inspect_json(container, "{{json .Config.Env}}", []):
        key, _, value = pair.partition("=")
        env[key] = value
    return env


def ctfd_lines(since):
    """(unix time, text) of CTFd's log lines since `since`, timed by Docker."""
    _, out = run("docker", "logs", "-t", "--since", since, CTFD_CONTAINER)
    lines = []
    for raw in out.splitlines():
        match = STAMP.match(raw)
        if match:
            lines.append((stamp_time(match), match.group(3)))
    return lines


def create_calls(since, stage):
    """chall-manager's log entries for CreateInstance since `since`; stage is "started call" or "finished call"."""
    _, out = run("docker", "logs", "--since", since, CM_CONTAINER)
    entries = []
    for raw in out.splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("msg") == stage and entry.get("grpc.method") == "CreateInstance":
            entries.append(entry)
    return entries


def instance_starts(since):
    """(start time, result, seconds) of each instance chall-manager was asked to create since `since`."""
    starts = []
    for entry in create_calls(since, "finished call"):
        seconds = float(entry.get("grpc.time_ms") or 0) / 1000
        finished = float(entry.get("ts") or 0)
        starts.append((finished - seconds, entry.get("grpc.code", "?"), seconds))
    return starts


def clicks(lines, teams):
    """Each start request in CTFd's log lines: when it succeeded and when the page then asked for the link."""
    found = []
    for i, (t, text) in enumerate(lines):
        m = REQUESTED.search(text)
        if not m:
            continue
        user, challenge = m.groups()
        click = {"time": t, "user": user, "challenge": challenge, "created": None, "asked": None}
        for later, later_text in lines[i + 1:]:
            if later > t + SCAN:
                break
            if click["created"] is None:
                created = CREATED.search(later_text)
                # in teams mode the plugin logs the team id here instead of the user id
                if created and created.group(1) == challenge and (teams or created.group(2) == user):
                    click["created"] = later
                continue
            if later > click["created"] + FOLLOW_UP:
                break
            asked = ASKED.search(later_text)
            if asked and asked.groups() == (user, challenge):
                click["asked"] = later
                break
        found.append(click)
    return found


def forwarded(click):
    """Whether chall-manager got this start request: the plugin turns some requests away itself, for example
    a second click while the first is still running, or a trainee without mana."""
    for entry in create_calls(str(int(click["time"]) - 1), "started call"):
        if float(entry.get("ts") or 0) >= click["time"] - 1:
            return True
    return False


def failed_start(click):
    """chall-manager's error result for this start request, if it answered with one."""
    for start, result, _ in instance_starts(str(int(click["time"]) - 1)):
        if start >= click["time"] - 1 and result != "OK":
            return result
    return None


def docker_networks(container):
    networks = []
    for info in inspect_json(container, "{{json .NetworkSettings.Networks}}", {}).values():
        address, length = info.get("IPAddress"), info.get("IPPrefixLen")
        if address and length:
            networks.append(ipaddress.ip_network(f"{address}/{length}", strict=False))
    return networks


def browser_addresses(pid, internal):
    """Source addresses of the connections to CTFd's port 8000 right now, without Docker's own networks."""
    _, out = run("nsenter", "-t", pid, "-n", "ss", "-Htn", "state", "established", timeout=10)
    found = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[-2].endswith(":8000"):
            continue
        host = parts[-1].rsplit(":", 1)[0].strip("[]")
        if host.startswith("::ffff:"):
            host = host[len("::ffff:"):]
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            continue
        if not address.is_loopback and not any(address in net for net in internal):
            found.add(str(address))
    return found


# ---------- CTFd ----------

class Ctfd:
    """A CTFd session like a browser's: cookies and the CSRF nonce. It never uses the system proxy."""

    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                  urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.nonce = None

    def call(self, method, path, form=None, body=None, timeout=30):
        """(HTTP status, body text, final URL); status 0 when CTFd could not be reached."""
        headers = {}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif path.startswith("/api/"):
            headers["Content-Type"] = "application/json"  # CTFd's API wants JSON requests
            if body is not None:
                data = json.dumps(body).encode()
        if self.nonce and method != "GET":
            headers["CSRF-Token"] = self.nonce
        request = urllib.request.Request(CTFD + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "replace"), r.geturl()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), CTFD + path
        except (urllib.error.URLError, OSError) as e:
            return 0, str(e), CTFD + path

    def api(self, method, path, body=None, timeout=30):
        status, text, _ = self.call(method, path, body=body, timeout=timeout)
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            data = {"message": text[:200]}
        return status, data

    def login(self, name, password):
        _, html, _ = self.call("GET", "/login")
        m = NONCE.search(html)
        if not m:
            return False
        self.call("POST", "/login", form={"name": name, "password": password, "nonce": m.group(1)})
        _, html, url = self.call("GET", "/challenges")
        m = NONCE.search(html)
        if not m or urllib.parse.urlparse(url).path.startswith("/login"):
            return False
        self.nonce = m.group(1)
        return True


def user_name(admin, user_id):
    if admin is None:
        return f"使用者 {user_id}"
    if user_id not in names:
        _, data = admin.api("GET", f"/api/v1/users/{user_id}")
        names[user_id] = (data.get("data") or {}).get("name") or f"使用者 {user_id}"
    return names[user_id]


# ---------- 1. containers, settings, resources ----------

def check_containers():
    section("1. container、設定與系統資源")
    running = True
    for container, label in ((CTFD_CONTAINER, "CTFd"), (CM_CONTAINER, "chall-manager")):
        state = inspect(container, "{{.State.Status}}|{{.Config.Image}}")
        if state is None:
            bad("E1", f"找不到 {label} container（{container}）")
            running = False
        elif not state.startswith("running|"):
            bad("E1", f"{label} container 沒有在執行（狀態 {state.split('|')[0]}）")
            running = False
        else:
            good(f"{label} 在執行（{state.split('|')[1]}）")
    return running


def admin_session():
    values = {}
    try:
        with open(ENV_FILE, encoding="utf-8") as f:
            for line in f:
                key, sep, value = line.rstrip("\r\n").partition("=")
                if sep:
                    values[key.strip()] = value
    except OSError:
        bad("A1", f"讀不到 {ENV_FILE}，需要管理員帳號的檢查會跳過")
        return None
    admin = Ctfd()
    if admin.login(values.get("CTFD_ADMIN_NAME", ""), values.get("CTFD_ADMIN_PASSWORD", "")):
        good("用 challsmith.env 的管理員帳號登入 CTFd 成功")
        return admin
    bad("A1", "用 challsmith.env 的管理員帳號登入 CTFd 失敗（密碼可能在 CTFd 改過），需要管理員的檢查會跳過")
    return None


def teams_mode(admin):
    if admin is None:
        return False
    _, data = admin.api("GET", "/api/v1/configs/user_mode")
    return (data.get("data") or {}).get("value") == "teams"


def check_settings(admin):
    try:
        with open(WAIT_FILE, encoding="ascii") as f:
            note(f"等候 container healthy 的上限：{f.read().strip()} 秒")
    except (OSError, ValueError):
        note("等候 container healthy 的上限：沒有設定，使用預設 30 秒")

    ctfd_env = container_env(CTFD_CONTAINER)
    no_proxy = ctfd_env.get("NO_PROXY", "") + "," + ctfd_env.get("no_proxy", "")
    if any(ctfd_env.get(k) for k in PROXY_KEYS) and "chall-manager" not in no_proxy:
        bad("P1", "CTFd container 設了代理伺服器，CTFd 呼叫 chall-manager 會繞去代理")
    else:
        good("CTFd container 沒有走代理伺服器")
    if any(container_env(CM_CONTAINER).get(k) for k in PROXY_KEYS):
        bad("P2", "chall-manager container 設了代理伺服器（照設計不該有）")
    else:
        good("chall-manager container 沒有代理伺服器設定")
    if ctfd_env.get("WORKER_CLASS", "gevent") == "sync":
        bad("K2", "CTFd 用 sync worker，比較久的啟動要求會被中斷")

    if admin is not None:
        _, data = admin.api("GET", "/api/v1/configs/chall-manager:chall-manager_api_timeout")
        value = str((data.get("data") or {}).get("value") or "")
        if value.isdigit() and int(value) < 60:
            bad("K1", f"CTFd 等 chall-manager 回應的上限只有 {value} 秒")
        elif value:
            good(f"CTFd 等 chall-manager 回應的上限是 {value} 秒")


def check_resources():
    disk = shutil.disk_usage("/var/lib/docker" if os.path.isdir("/var/lib/docker") else "/")
    free_gb = disk.free / 1e9
    available_mb = None
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    available_mb = int(line.split()[1]) // 1024
    except (OSError, ValueError):
        pass
    load = os.getloadavg()[0]
    cpus = os.cpu_count() or 1
    found = len(problems)
    if free_gb < 5 or disk.free < disk.total * 0.1:
        bad("R1", f"磁碟只剩 {free_gb:.1f} GB")
    if available_mb is not None and available_mb < 500:
        bad("R2", f"可用記憶體只剩 {available_mb} MB")
    if load > cpus:
        bad("R3", f"系統很忙（一分鐘平均負載 {load:.1f}，CPU {cpus} 核）")
    if len(problems) == found:
        good(f"系統資源足夠：磁碟剩 {free_gb:.0f} GB，可用記憶體 {available_mb} MB，負載 {load:.1f}（CPU {cpus} 核）")


# ---------- 2. history ----------

def check_history(admin, teams):
    section("2. 最近一天的啟動記錄")
    started = docker_time(inspect(CTFD_CONTAINER, "{{.State.StartedAt}}") or "")
    if started:
        note(f"記錄從 {clock(started)} 開始（CTFd container 重建或重開機前的記錄已經沒有了）")
    starts = instance_starts("24h")
    created = [s for s in starts if s[1] == "OK"]
    already = [s for s in starts if s[1] == "AlreadyExists"]
    failed = Counter(s[1] for s in starts if s[1] not in ("OK", "AlreadyExists"))
    if not starts:
        note("最近一天沒有建立 instance 的記錄")
    if created:
        seconds = [s[2] for s in created]
        note(f"chall-manager 建立成功 {len(created)} 次，平均 {sum(seconds) / len(seconds):.0f} 秒，最久 {max(seconds):.0f} 秒")
        if max(seconds) > SLOW:
            bad("L2", f"最近一天建立 instance 最久花了 {max(seconds):.0f} 秒")
    if already:
        note(f"有 {len(already)} 次是已經有 instance 又按啟動，這是正常的")
    if failed:
        text = "、".join(f"{CM_RESULTS.get(code, code)} {n} 次" for code, n in failed.items())
        bad("L1", f"chall-manager 建立失敗：{text}")

    history = [c for c in clicks(ctfd_lines("24h"), teams) if c["created"]]
    missed = [c for c in history if c["asked"] is None]
    if history and not missed:
        good(f"{len(history)} 次啟動成功後，瀏覽器都有馬上來讀連結")
    if missed:
        bad("H1", f"有 {len(missed)} 次啟動成功後，瀏覽器沒有來讀連結（回應可能沒送到瀏覽器）")
        for c in missed[-5:]:
            note(f"{clock(c['time'])} {user_name(admin, c['user'])} 啟動題目 {c['challenge']}，"
                 f"伺服器 {c['created'] - c['time']:.0f} 秒就建好了")


# ---------- 3. self test ----------

def pick_challenge(admin, wanted):
    _, data = admin.api("GET", "/api/v1/challenges?view=admin")
    challenges = [c for c in data.get("data") or [] if c.get("type") == "dynamic_iac"]
    if wanted:
        for c in challenges:
            if str(c["id"]) == wanted or c["name"] == wanted:
                return c["id"]
        note(f"找不到 instance 題目 {wanted}")
        return None
    if not challenges:
        note("CTFd 裡沒有 instance 題目")
        return None
    print("  可以測試的題目（ID 與名稱）：")
    for c in challenges[:40]:
        print(f"    {c['id']:>5}  {c['name']}")
    answer = ask("要自我測試哪一題？輸入題目 ID（直接按 Enter 跳過）：")
    return int(answer) if answer.isdigit() else None


def self_test(admin, wanted, teams):
    section("3. 自我測試：用臨時帳號啟動一個 instance")
    if admin is None:
        note("沒有管理員登入，跳過")
        return
    if teams:
        note("CTFd 是隊伍模式，臨時帳號沒有隊伍，跳過")
        return
    challenge = pick_challenge(admin, wanted)
    if challenge is None:
        note("跳過")
        return
    _, data = admin.api("GET", f"/api/v1/challenges/{challenge}")
    if (data.get("data") or {}).get("shared"):
        note("這題是大家共用一個 instance，自我測試會影響其他人，跳過")
        return
    name = "diag-" + secrets.token_hex(4)
    password = secrets.token_hex(16)
    status, data = admin.api("POST", "/api/v1/users", {"name": name, "email": name + "@example.invalid",
                                                        "password": password, "verified": True, "hidden": True})
    if not data.get("success"):
        bad("T1", f"建立臨時帳號失敗（HTTP {status}）")
        return
    try:
        start_and_remove(challenge, name, password)
    finally:
        admin.api("DELETE", f"/api/v1/users/{data['data']['id']}")
        note(f"臨時帳號 {name} 已刪除")


def start_and_remove(challenge, name, password):
    user = Ctfd()
    if not user.login(name, password):
        bad("T1", "臨時帳號登入 CTFd 失敗")
        return
    note(f"對題目 {challenge} 按下啟動，等伺服器回應……")
    started = time.time()
    status, data = user.api("POST", INSTANCE_API, {"challengeId": str(challenge)}, timeout=900)
    seconds = time.time() - started
    if status != 200 or not data.get("success"):
        bad("T1", f"啟動失敗（HTTP {status}）：{str(data.get('message') or '')[:120]}")
        return
    numbers.append(f"自我測試 {seconds:.0f} 秒")
    if (data.get("data") or {}).get("connectionInfo"):
        good(f"{seconds:.0f} 秒後收到回應，回應裡就有連結")
    else:
        bad("T2", f"{seconds:.0f} 秒後回應成功，但回應裡沒有連結")
    if seconds > SLOW:
        bad("T3", f"建立花了 {seconds:.0f} 秒，偏慢")
    _, data = user.api("GET", f"{INSTANCE_API}?challengeId={challenge}")
    if not (data.get("data") or {}).get("connectionInfo"):
        bad("T4", "接著讀取 instance 資訊時沒有連結")
    status, data = user.api("DELETE", INSTANCE_API, {"challengeId": str(challenge)}, timeout=300)
    if data.get("success"):
        note("測試用的 instance 已刪除")
    else:
        note(f"測試用的 instance 沒刪掉（HTTP {status}），到期後會自動清除")


# ---------- 4. the click in the browser ----------

def watch(admin, teams):
    section("4. 觀察你在瀏覽器按的那一次")
    print("  請先在瀏覽器按 F12 打開開發者工具，切到 Console 分頁（等一下看有沒有紅字）。")
    print("  接著打開一題 instance 題目，按一次啟動，然後留意按鈕上的字怎麼變。")
    print("  畫面上如果已經有 instance，先按 Destroy，再按啟動。")
    print(f"  我最多等 {WATCH // 60} 分鐘，看到結果會提早結束；想跳過請按 Ctrl+C。", flush=True)
    pid = inspect(CTFD_CONTAINER, "{{.State.Pid}}")
    internal = docker_networks(CTFD_CONTAINER)
    began = time.time()
    addresses = set()
    click = None
    try:
        while time.time() - began < WATCH:
            time.sleep(2)
            if pid:
                addresses |= browser_addresses(pid, internal)
            lines = [line for line in ctfd_lines(str(int(began) - 1)) if line[0] >= began]
            found = clicks(lines, teams)
            if not found:
                continue
            click = found[0]
            if click["asked"]:
                break
            if click["created"] and time.time() > click["created"] + FOLLOW_UP + 3:
                break
            if click["created"] is None and failed_start(click):
                break
            if click["created"] is None and time.time() > click["time"] + 10 and not forwarded(click):
                break
    except KeyboardInterrupt:
        print()
        note("已跳過")
        return
    judge(admin, click, addresses)


def judge(admin, click, addresses):
    if click is None:
        bad("W3", f"等了 {WATCH // 60} 分鐘都沒收到啟動要求：按鈕送出的要求沒有到 CTFd")
        return
    note(f"{clock(click['time'])} 收到 {user_name(admin, click['user'])} 啟動題目 {click['challenge']} 的要求")
    if click["created"] is None:
        result = failed_start(click)
        if result == "AlreadyExists":
            bad("W6", "這題你已經有 instance 了：請先按 Destroy，再重跑一次這支腳本")
        elif result:
            bad("W4", f"建立失敗：{CM_RESULTS.get(result, result)}")
        elif not forwarded(click):
            bad("W8", "CTFd 收到要求，但沒有交給 chall-manager（可能點太快重複按，或 mana 不夠）")
        else:
            bad("W7", f"過了 {time.time() - click['time']:.0f} 秒還沒建好")
        return
    seconds = click["created"] - click["time"]
    numbers.append(f"這次 {seconds:.0f} 秒")
    if seconds > SLOW:
        bad("W5", f"這次建立花了 {seconds:.0f} 秒，偏慢")
    shown = ask("瀏覽器畫面有沒有自己出現連結？有就輸入 y，沒有輸入 n，再按 Enter：")
    if shown == "n":
        ask_browser()
    if click["asked"] and shown == "n":
        bad("W2", f"伺服器 {seconds:.0f} 秒建好，瀏覽器也馬上來讀了連結，但畫面沒顯示：問題在網頁這一端")
    elif click["asked"]:
        good(f"伺服器 {seconds:.0f} 秒建好，瀏覽器也馬上來讀了連結")
    elif shown == "y":
        note("伺服器沒看到瀏覽器來讀連結，但畫面有顯示，可能用了瀏覽器暫存的資料")
    else:
        bad("W1", f"伺服器 {seconds:.0f} 秒就建好並回應了，但瀏覽器沒有接著來讀連結：回應在半路不見了")
    if addresses:
        note("這段時間連到 CTFd 的來源 IP：" + "、".join(sorted(addresses)))
        mine = ask("裡面有你電腦的 IP 嗎？（Windows 可用 ipconfig 查）有輸入 y，沒有輸入 n，不確定直接按 Enter：")
        if mine == "n":
            bad("X1", "瀏覽器不是直接連到 CTFd，中間經過別台機器（多半是公司的代理伺服器）")
    else:
        note("這段時間看不到從外部連到 CTFd 的來源 IP")


def ask_browser():
    """What the page itself showed: the plugin sets the button to Waiting... before it sends the request and
    to Launch an instance when the request ends, so the button text tells how far the page's code got."""
    button = ask("按下後按鈕上的字最後是哪一個？1 = 一直是 Launch the challenge，2 = 變成 Launch an instance，"
                 "3 = 停在 Waiting...，不確定直接按 Enter：")
    if button == "1":
        bad("B1", "按鈕的字完全沒變：網頁上的程式沒有改到你看到的那個按鈕")
    elif button == "2":
        bad("B2", "按鈕變成 Launch an instance：網頁有送出要求，但收到的回應不是成功")
    elif button == "3":
        bad("B3", "按鈕停在 Waiting...：網頁一直沒收到回應")
    word = ask("Console 分頁有沒有紅字？有就輸入紅字的第一個英文單字，沒有直接按 Enter：", lower=False)
    word = re.sub(r"[^A-Za-z0-9_.:-]", "", word)[:30]
    if word:
        bad("C1", f"Console 有紅字：{word}")
        numbers.append(f"Console {word}")


# ---------- summary ----------

def summary():
    section("結論")
    if not problems:
        print("  沒有發現問題")
    for code, text in problems:
        print(f"  {code}  {text}")
    codes = list(dict.fromkeys(code for code, _ in problems))
    for code in codes:
        if code in HINTS:
            print(f"  {HINTS[code]}")
    line = "、".join(codes) or "全部正常"
    if numbers:
        line += "，" + "，".join(numbers)
    print(f"\n  請記住這一行，回來告訴我：{line}\n", flush=True)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if os.geteuid() != 0:
        print("請用 sudo 執行：sudo python3 instance-diag.py")
        return 1
    if not shutil.which("docker"):
        print("找不到 docker 指令，請在 challsmith 的 VM 上執行")
        return 1
    print("challsmith instance 啟動診斷（不會印出任何密碼或 flag）")
    if check_containers():
        admin = admin_session()
        teams = teams_mode(admin)
        check_settings(admin)
        check_resources()
        check_history(admin, teams)
        self_test(admin, sys.argv[1] if len(sys.argv) > 1 else None, teams)
        watch(admin, teams)
    summary()
    return 0


if __name__ == "__main__":
    sys.exit(main())
