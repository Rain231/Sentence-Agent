# -*- coding: utf-8 -*-
"""
English Agent V1.0.1 端到端回归测试（独立临时副本，绝不触碰真实数据）。

用法：
    python3 tests/regression_v101.py

做四件事：
  1. 把 Sentence_Agent + English_Agent/data 复制到 /tmp/ea_v101_test_xxx（不含真实 study.db）
  2. 在临时副本上跑 K-02 数据库故障注入（tests/db_fault_injection_v101.py）
  3. 起临时服务（随机空闲端口，临时随机密码），逐项跑 HTTP 回归：
     K-01 CSRF/标签页/重启、K-03/K-04 登录跳转、K-10 非法输入、
     造句/错题/口语/学习报告、并发写入、服务重启后的会话失效、退出/重登
  4. 结果写入 tests/results/regression_v101.json，并核对临时库记录数
"""
import http.client
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_SA = os.path.join(ROOT, "Sentence_Agent")
SRC_DATA = os.path.join(ROOT, "English_Agent", "data")
RESULTS_DIR = os.path.join(ROOT, "tests", "results")
TEST_USER = "admin"
TEST_PW = "V101-Regress!Test#2026"

CASES = []


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:600]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


# ---------------------------------------------------------------------------
# HTTP 客户端（不自动跟随跳转，手动管理 Cookie / CSRF）
# ---------------------------------------------------------------------------
class Response:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = {k.lower(): v for k, v in headers}
        self.body = body

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8"))
        except Exception:
            return None

    def header(self, name):
        return self.headers.get(name.lower(), "")


class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = None   # session cookie 值
        self.csrf = None

    def req(self, method, path, body=None, headers=None, raw=None, cookie="__default__"):
        h = {"Connection": "close"}
        ck = self.cookie if cookie == "__default__" else cookie
        if ck:
            h["Cookie"] = "session=" + ck
        data = None
        if raw is not None:
            data = raw
            h["Content-Type"] = "application/json"
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            h["Content-Type"] = "application/json"
        if headers:
            h.update(headers)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            conn.request(method, path, body=data, headers=h)
            r = conn.getresponse()
            b = r.read()
            return Response(r.status, r.getheaders(), b)
        finally:
            conn.close()

    def post(self, path, body, csrf=True, headers=None):
        h = dict(headers or {})
        if csrf and self.csrf:
            h["X-CSRF-Token"] = self.csrf
        return self.req("POST", path, body, headers=h)

    def login(self, username=TEST_USER, password=TEST_PW):
        r = self.req("POST", "/api/auth/login", {"username": username, "password": password})
        data = r.json() or {}
        if r.status == 200 and data.get("ok"):
            m = re.search(r"session=([^;,\s]+)", r.header("set-cookie"))
            self.cookie = m.group(1) if m else None
            self.csrf = data.get("csrf_token")
        return r


# ---------------------------------------------------------------------------
# 临时环境准备
# ---------------------------------------------------------------------------
def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def copy_tree(dst_root):
    ign = shutil.ignore_patterns("__pycache__", "*.pyc", "audio", "study.db",
                                 "study.db-*", "api_usage.json", "*.log")
    shutil.copytree(SRC_SA, os.path.join(dst_root, "Sentence_Agent"), ignore=ign)
    shutil.copytree(SRC_DATA, os.path.join(dst_root, "English_Agent", "data"))


def make_password_hash(sa_dir):
    code = ("import sys; sys.path.insert(0, %r); import auth; "
            "print(auth.generate_password_hash(%r))" % (sa_dir, TEST_PW))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError("生成密码哈希失败: " + out.stderr[-400:])
    return out.stdout.strip().splitlines()[-1]


def server_env(pw_hash):
    env = dict(os.environ)
    env.update({
        "OWNER_USERNAME": TEST_USER,
        "OWNER_PASSWORD_HASH": pw_hash,
        "FORCE_SECURE_COOKIE": "0",
        "DEEPSEEK_API_KEY": "",
        "PYTHONUNBUFFERED": "1",
    })
    return env


def start_server(sa_dir, port, env, logpath):
    logf = open(logpath, "ab")
    proc = subprocess.Popen([sys.executable, "server.py", str(port)],
                            cwd=sa_dir, env=env, stdout=logf, stderr=logf)
    logf.close()
    deadline = time.time() + 20
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("服务启动即退出，见日志 " + logpath)
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            c.request("GET", "/api/health")
            r = c.getresponse()
            r.read()
            c.close()
            if r.status == 200:
                return proc
        except Exception:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("服务启动超时 " + logpath)


def stop_server(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def lsof_db_count(pid):
    try:
        out = subprocess.run(["lsof", "-p", str(pid), "-Fn"], capture_output=True,
                             text=True, timeout=10).stdout
    except Exception:
        return -1
    return len([ln for ln in out.splitlines()
                if ln.startswith("n") and ln.strip().endswith("study.db")])


def valid_submit(client, answer="She drinks milk every morning.",
                 question="她每天早上喝牛奶。",
                 reference="She drinks milk every morning.", mode="sentence",
                 extra=None, csrf_header=True):
    payload = {"mode": mode, "question": question, "reference": reference, "answer": answer}
    if extra:
        payload.update(extra)
    h = {"X-CSRF-Token": client.csrf} if (csrf_header and client.csrf) else {}
    return client.req("POST", "/api/submit", payload, headers=h)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="ea_v101_test_")
    print("临时目录:", tmp)
    result = {"time": datetime.now().isoformat(timespec="seconds"), "temp_dir": tmp,
              "cases": CASES}
    log_name = "server_v101.log"
    proc = None
    try:
        # ---------- 0. 准备临时副本 ----------
        copy_tree(tmp)
        sa_dir = os.path.join(tmp, "Sentence_Agent")
        port = free_port()
        pw_hash = make_password_hash(sa_dir)
        env = server_env(pw_hash)

        # ---------- K-02 故障注入（独立副本，防止和 HTTP 测试库互相影响） ----------
        print("\n=== K-02 数据库故障注入（独立临时副本）===")
        fault_root = os.path.join(tmp, "fault_only")
        os.makedirs(fault_root)
        copy_tree(fault_root)
        fault_sa = os.path.join(fault_root, "Sentence_Agent")
        fault_json = os.path.join(RESULTS_DIR, "db_fault_injection_v101.json")
        fi = subprocess.run(
            [sys.executable, os.path.join(ROOT, "tests", "db_fault_injection_v101.py"),
             fault_sa, fault_json],
            capture_output=True, text=True, timeout=120)
        print(fi.stdout.strip())
        if fi.returncode != 0:
            print(fi.stderr[-800:])
        fi_data = {}
        if os.path.exists(fault_json):
            fi_data = json.load(open(fault_json, encoding="utf-8"))
        with open(os.path.join(RESULTS_DIR, "db_fault_injection_v101.log"), "w",
                  encoding="utf-8") as f:
            f.write(fi.stdout + "\n" + fi.stderr)
        check("K02-FI", "数据库故障注入 7 项全部通过",
              fi.returncode == 0 and fi_data.get("passed") == fi_data.get("total") == 7,
              f"passed={fi_data.get('passed')}/{fi_data.get('total')}")

        # ---------- 启动临时服务 ----------
        server_log = os.path.join(tmp, log_name)
        proc = start_server(sa_dir, port, env, server_log)
        print("临时服务已启动，端口:", port, "PID:", proc.pid)
        anon = Client(port)

        # =====================================================================
        # A. 未登录访问：公开页 / 登录页 / 私人页 302 / 私人 API 401（K-03/K-04）
        # =====================================================================
        print("\n=== A. 未登录访问与登录页（K-03/K-04）===")
        r = anon.req("GET", "/")
        check("K03-01", "公开首页 GET / → 200", r.status == 200 and "login" in r.text.lower(),
              f"status={r.status} len={len(r.body)}")
        r = anon.req("GET", "/login")
        check("K03-02", "登录页 GET /login → 200 且引用 login.js",
              r.status == 200 and "/static/login.js" in r.text and "login.js" in r.text,
              f"status={r.status}")
        r = anon.req("GET", "/app")
        loc = r.header("location")
        check("K04-01", "未登录访问 /app → 302 /login?next=%2Fapp（无 expired）",
              r.status == 302 and loc == "/login?next=%2Fapp", f"status={r.status} loc={loc!r}")
        r = anon.req("GET", "/dialogue")
        check("K04-02", "未登录访问 /dialogue → 302 /login?next=%2Fdialogue",
              r.status == 302 and r.header("location") == "/login?next=%2Fdialogue",
              f"status={r.status} loc={r.header('location')!r}")
        r = anon.req("GET", "/coach")
        check("K04-03", "未登录访问 /coach → 302 /login?next=%2Fcoach",
              r.status == 302 and r.header("location") == "/login?next=%2Fcoach",
              f"status={r.status} loc={r.header('location')!r}")

        api401 = ["/api/stats", "/api/errors", "/api/kb_stats", "/api/question?mode=sentence",
                  "/api/coach/summary", "/api/coach/abilities", "/api/coach/plan",
                  "/api/coach/review", "/api/coach/weekly", "/api/coach/export",
                  "/api/dialogue/scenes", "/api/dialogue/sessions", "/api/dialogue/weak_points",
                  "/api/dialogue/asr_status", "/api/dialogue/api_usage", "/api/auth/csrf"]
        bad = []
        for p in api401:
            rr = anon.req("GET", p)
            d = rr.json() or {}
            if not (rr.status == 401 and d.get("error") == "unauthorized"
                    and d.get("redirect") == "/login" and d.get("message")):
                bad.append(f"{p}->{rr.status}:{rr.text[:80]}")
        check("K04-04", f"未登录访问 {len(api401)} 个私人 GET API → 全部 401 JSON",
              not bad, "; ".join(bad))
        rr = anon.req("POST", "/api/submit", {"mode": "sentence", "question": "q", "answer": "a"})
        check("K04-05", "未登录 POST /api/submit → 401", rr.status == 401 and
              (rr.json() or {}).get("error") == "unauthorized", f"status={rr.status}")
        check("PUB-01", "公开 /api/health → 200", anon.req("GET", "/api/health").status == 200)
        rr = anon.req("GET", "/api/public/progress")
        check("PUB-02", "公开 /api/public/progress → 200 且不含 csrf/题目原文",
              rr.status == 200 and "csrf" not in rr.text.lower() and "question" not in rr.text,
              f"status={rr.status}")
        rr = anon.req("GET", "/api/auth/status")
        d = rr.json() or {}
        check("PUB-03", "未登录 /api/auth/status → authenticated=False，无 csrf",
              rr.status == 200 and d.get("authenticated") is False and "csrf" not in rr.text,
              rr.text[:120])

        # =====================================================================
        # B. 登录 + CSRF（K-01）
        # =====================================================================
        print("\n=== B. 登录 / CSRF（K-01）===")
        r = anon.login(password="WrongPassword!")
        check("K01-00", "错误密码登录 → 401 明确提示",
              r.status == 401 and "错误" in (r.json() or {}).get("error", ""),
              f"status={r.status} body={r.text[:100]}")

        alice = Client(port)
        r = alice.login()
        d = r.json() or {}
        sc = r.header("set-cookie")
        check("K01-01", "正确登录 → 200 + csrf_token + 安全 Set-Cookie",
              r.status == 200 and d.get("ok") is True and isinstance(d.get("csrf_token"), str)
              and len(d["csrf_token"]) >= 16 and alice.cookie
              and "HttpOnly" in sc and "SameSite=Lax" in sc and "Path=/" in sc
              and "Max-Age=604800" in sc,
              f"status={r.status} cookie_flags={sc!r}")
        check("K01-02", "CSRF token 与 session cookie 不同值、响应 no-store",
              alice.csrf != alice.cookie and r.header("cache-control") == "no-store",
              f"csrf_len={len(alice.csrf or '')}")

        # 新标签页：有 Cookie 没 token → 403；GET /api/auth/csrf 取回 → 成功
        r = valid_submit(alice, csrf_header=False)
        d = r.json() or {}
        check("K01-03", "新标签页无 token 提交 → 403 明确错误（不是静默失败）",
              r.status == 403 and "CSRF" in d.get("error", ""), f"status={r.status} {r.text[:120]}")
        r = alice.req("GET", "/api/auth/csrf")
        d2 = r.json() or {}
        check("K01-04", "新标签页 GET /api/auth/csrf → 取回同一 token，no-store",
              r.status == 200 and d2.get("csrf_token") == alice.csrf
              and r.header("cache-control") == "no-store",
              f"status={r.status} match={d2.get('csrf_token') == alice.csrf}")
        r = valid_submit(alice)
        d = r.json() or {}
        check("K01-05", "新标签页带 X-CSRF-Token 提交造句 → 200 判对并入库",
              r.status == 200 and d.get("correct") is True and isinstance(d.get("record_id"), int),
              f"status={r.status} {r.text[:120]}")

        # 刷新页面：同一 Cookie 同一 token 再提交
        r = valid_submit(alice, answer="She drinks milk every morning.")
        check("K01-06", "刷新页面（同 Cookie 同 token）再次提交 → 200",
              r.status == 200 and (r.json() or {}).get("correct") is True, f"status={r.status}")

        # 浏览器重启模拟：新客户端仅有持久 Cookie，无内存 token
        bob = Client(port)
        bob.cookie = alice.cookie
        r = bob.req("GET", "/app")
        check("K01-07", "浏览器重启：仅凭持久 Cookie 访问 /app → 200",
              r.status == 200 and "<html" in r.text.lower(), f"status={r.status}")
        st = bob.req("GET", "/api/auth/status").json() or {}
        check("K01-08", "浏览器重启：/api/auth/status → authenticated=True",
              st.get("authenticated") is True, st)
        r = bob.req("GET", "/api/auth/csrf")
        d = r.json() or {}
        check("K01-09", "浏览器重启：GET /api/auth/csrf → 200 重新拿到 token",
              r.status == 200 and d.get("csrf_token") == alice.csrf, f"status={r.status}")
        bob.csrf = d.get("csrf_token")
        r = valid_submit(bob)
        check("K01-10", "浏览器重启：带 token 提交造句 → 200",
              r.status == 200 and (r.json() or {}).get("correct") is True, f"status={r.status}")

        # 错误 token / 别的会话 token / body 传 token
        r = alice.req("POST", "/api/submit",
                      {"mode": "sentence", "question": "q", "reference": "She likes milk.",
                       "answer": "She likes milk."},
                      headers={"X-CSRF-Token": "wrong-token-123"})
        check("K01-11", "错误 CSRF token → 403", r.status == 403, f"status={r.status}")
        carol = Client(port)
        carol.login()
        r = alice.req("POST", "/api/submit",
                      {"mode": "sentence", "question": "q", "reference": "She likes milk.",
                       "answer": "She likes milk."},
                      headers={"X-CSRF-Token": carol.csrf})
        check("K01-12", "用其他会话的 CSRF token → 403（会话绑定）", r.status == 403,
              f"status={r.status}")
        r = alice.req("POST", "/api/submit",
                      {"mode": "sentence", "question": "她喜欢牛奶。",
                       "reference": "She likes milk.", "answer": "She likes milk.",
                       "csrf_token": alice.csrf})
        check("K01-13", "JSON 体 csrf_token（无头部）→ 200（兼容路径）", r.status == 200,
              f"status={r.status}")

        # 令牌不外泄
        r = anon.req("GET", "/api/public/progress")
        check("K01-14", "公开 API 不泄露 CSRF token / 会话信息",
              alice.csrf not in r.text and alice.cookie not in r.text, "checked")
        html = anon.req("GET", "/").text + anon.req("GET", "/login").text
        check("K01-15", "公开页面 HTML 不内嵌 CSRF token",
              alice.csrf not in html and "csrf_token" not in html, "checked")
        # /api/auth/csrf 必须登录
        r = anon.req("GET", "/api/auth/csrf")
        check("K01-16", "未登录 GET /api/auth/csrf → 401", r.status == 401, f"status={r.status}")

        # =====================================================================
        # C. 登录入口 / 跳转 / 前端脚本关键逻辑（P1）
        # =====================================================================
        print("\n=== C. 登录入口与前端脚本（P1）===")
        login_js = anon.req("GET", "/static/login.js").text
        auth_js = anon.req("GET", "/static/auth_helper.js").text
        home_js = anon.req("GET", "/static/public_home.js").text
        app_js = anon.req("GET", "/static/app.js").text
        coach_js = anon.req("GET", "/static/coach.js").text
        dia_js = anon.req("GET", "/static/dialogue.js").text
        coach_html = anon.req("GET", "/static/coach.html").text
        dia_html = anon.req("GET", "/static/dialogue.html").text

        ok = all(k in login_js for k in ("expired", "next", "location.replace",
                                         "/api/auth/status", "sessionStorage", "csrf_token"))
        check("P1-01", "login.js：读取 next/expired、已登录跳转、写 token 后跳目标页", ok,
              "missing=" + str([k for k in ("expired", "next", "location.replace",
                                            "/api/auth/status", "sessionStorage", "csrf_token")
                               if k not in login_js]))
        check("P1-02", "login.js：登录过期文案明确", "登录已过期" in login_js, "checked")
        ok = all(k in auth_js for k in ("X-CSRF-Token", "/api/auth/csrf",
                                        "redirectToLogin", "logout-link", "/api/auth/logout"))
        check("P1-03", "auth_helper.js：统一注入 CSRF、403 重取重试、401 跳登录、POST 退出", ok,
              "checked")
        ok = ("/api/auth/status" in home_js and "进入学习区" in home_js and "/app" in home_js)
        check("K03-03", "public_home.js：已登录时首页按钮改为「进入学习区」→ /app", ok, "checked")
        ok = ("disabled = false" in app_js and "renderError" in app_js
              and "提交失败" in app_js and "还保留在输入框" in app_js)
        check("K08-01", "app.js：切题恢复输入框、提交失败显示明确错误且不丢答案", ok, "checked")
        ok = ("global-error" in dia_js and "mode-note" in dia_js and "used_llm" in dia_js
              and "error" in dia_js)
        check("P1-04", "dialogue.js：全局错误条、本地模板提示、失败回填输入框", ok, "checked")
        check("P1-05", "dialogue.html 含 #global-error 与 #mode-note 元素",
              'id="global-error"' in dia_html and 'id="mode-note"' in dia_html, "checked")
        ok = ("load-error" in coach_js and "export-status" in coach_js
              and "escapeHtml" in coach_js and "提问失败" in coach_js)
        check("P1-06", "coach.js：加载失败提示、导出失败提示、HTML 转义、提问失败提示", ok,
              "checked")
        check("P1-07", "coach.html 含 #export-status 元素", 'id="export-status"' in coach_html,
              "checked")

        # =====================================================================
        # D. 造句提交 / 错题 / 复习（正常业务流）
        # =====================================================================
        print("\n=== D. 造句 / 错题 / 复习 ===")
        base = alice.req("GET", "/api/stats").json()
        base_total = base["total"]
        base_eb = base["error_bank_count"]

        r = valid_submit(alice, answer="She drinks milk every morning.")
        d = r.json() or {}
        check("D-01", "正确造句提交 → 200 / correct=True / mastery=已掌握",
              r.status == 200 and d.get("correct") is True and d.get("mastery") == "已掌握"
              and isinstance(d.get("record_id"), int), r.text[:140])

        r = valid_submit(alice, answer="She drinking milk every morning.")
        d = r.json() or {}
        check("K07-HTTP-01", "错句提交 → 200 / correct=False / 命中 be 动词 规则",
              r.status == 200 and d.get("correct") is False
              and "be 动词" in (d.get("error_types") or [])
              and d.get("mastery") == "未掌握", r.text[:160])

        r = valid_submit(alice, answer="I goes to school yesterday.",
                         question="我昨天去上学了。", reference="I went to school yesterday.")
        d = r.json() or {}
        check("K07-HTTP-02", "I goes to school yesterday → 判错且指出主谓一致+过去式",
              r.status == 200 and d.get("correct") is False
              and "主谓一致" in (d.get("error_types") or []),
              r.text[:200])

        stats = alice.req("GET", "/api/stats").json()
        check("D-02", "学习统计：total +3，error_bank +2，正确率同步",
              stats["total"] == base_total + 3 and stats["error_bank_count"] == base_eb + 2
              and stats["correct"] == base["correct"] + 1,
              f"total {base_total}->{stats['total']}, eb {base_eb}->{stats['error_bank_count']}")

        errs = alice.req("GET", "/api/errors").json() or {}
        items = errs.get("items", [])
        check("D-03", "错题列表返回 2 条，字段完整（question/reference/error_reason/review_count）",
              len(items) == 2 and all(k in items[0] for k in
                                      ("id", "question", "reference", "user_answer",
                                       "correct_answer", "error_reason", "review_count")),
              f"n={len(items)} keys={list(items[0].keys()) if items else []}")
        eid = items[0]["id"]

        qr = alice.req("GET", "/api/question?mode=review")
        qd = qr.json() or {}
        check("D-04", "错题复习出题 GET /api/question?mode=review → 带 error_id",
              qr.status == 200 and qd.get("mode") == "review"
              and qd.get("error_id") in [it["id"] for it in items], qr.text[:140])

        r = alice.post("/api/mark_reviewed", {"error_id": eid})
        check("D-05", "mark_reviewed 正常 → 200 ok，review_count 变 1",
              r.status == 200 and (r.json() or {}).get("ok") is True, f"{r.status} {r.text[:100]}")
        items2 = (alice.req("GET", "/api/errors").json() or {}).get("items", [])
        db_path = os.path.join(tmp, "Sentence_Agent", "study.db")
        con = sqlite3.connect(db_path)
        con.row_factory = sqlite3.Row
        row = con.execute(
            "SELECT review_count, mastered FROM error_bank WHERE id=?", (eid,)).fetchone()
        con.close()
        check("D-06", "复习后从待复习列表移除，且历史记录标记为已掌握",
              all(it["id"] != eid for it in items2)
              and row is not None and row["review_count"] == 1 and row["mastered"] == 1,
              {"remaining": [it["id"] for it in items2],
               "review_count": None if row is None else row["review_count"],
               "mastered": None if row is None else row["mastered"]})
        r = alice.post("/api/mark_reviewed", {"error_id": eid})
        con = sqlite3.connect(db_path)
        con.row_factory = sqlite3.Row
        row2 = con.execute(
            "SELECT review_count, mastered FROM error_bank WHERE id=?", (eid,)).fetchone()
        con.close()
        check("D-07", "再次标记已掌握 → 历史计数累计为 2",
              r.status == 200 and row2 is not None
              and row2["review_count"] == 2 and row2["mastered"] == 1,
              {"review_count": None if row2 is None else row2["review_count"],
               "mastered": None if row2 is None else row2["mastered"]})
        r = alice.post("/api/mark_reviewed", {"error_id": 999999})
        check("D-08", "不存在的 error_id → 404 明确提示",
              r.status == 404 and (r.json() or {}).get("error"), f"{r.status} {r.text[:100]}")

        remaining = (alice.req("GET", "/api/errors").json() or {}).get("items", [])
        ignore_target = remaining[0] if remaining else None
        r = alice.post("/api/ignore_error", {
            "error_id": ignore_target["id"] if ignore_target else 0,
            "item_id": ignore_target.get("sentence_id", "") if ignore_target else "",
        })
        after_ignore = (alice.req("GET", "/api/errors").json() or {}).get("items", [])
        check("D-09", "不用学 → 错题从列表移除并返回 ignored=True",
              ignore_target is not None and r.status == 200
              and (r.json() or {}).get("ignored") is True
              and all(it["id"] != ignore_target["id"] for it in after_ignore),
              {"status": r.status, "remaining": [it["id"] for it in after_ignore]})

        # =====================================================================
        # E. K-10 异常输入与参数校验
        # =====================================================================
        print("\n=== E. 异常输入与参数校验（K-10）===")
        before = alice.req("GET", "/api/stats").json()

        r = alice.req("POST", "/api/submit", raw=b'{"mode":"sentence", "question": bad',
                      headers={"X-CSRF-Token": alice.csrf})
        check("K10-01", "非法 JSON → 400「请求格式错误」",
              r.status == 400 and "请求格式错误" in (r.json() or {}).get("error", ""),
              f"{r.status} {r.text[:120]}")
        r = alice.req("POST", "/api/submit", raw=b"", headers={"X-CSRF-Token": alice.csrf})
        check("K10-02", "空请求体 → 400 字段校验提示（不写垃圾记录）",
              r.status == 400, f"{r.status} {r.text[:120]}")
        r = alice.req("POST", "/api/submit", raw=b'{"mode":"sentence","question":"\xff\xfe"}',
                      headers={"X-CSRF-Token": alice.csrf})
        check("K10-03", "非 UTF-8 请求体 → 400", r.status == 400, f"{r.status} {r.text[:120]}")

        bad_payloads = [
            ("K10-04", "mode=None", dict(mode=None)),
            ("K10-05", "mode=hack", dict(mode="hack")),
            ("K10-06", "answer=123(数字)", dict(answer=123)),
            ("K10-07", "answer 全空格", dict(answer="   ")),
            ("K10-08", "question 缺失", dict(question="__OMIT__")),
            ("K10-09", "independent='yes'(非布尔)", dict(independent="yes")),
            ("K10-10", "reference 超长(3000字)", dict(reference="a" * 3000)),
            ("K10-11", "answer 超长(3000字)", dict(answer="a" * 3000)),
        ]
        for cid, label, override in bad_payloads:
            payload = {"mode": "sentence", "question": "她喜欢牛奶。",
                       "reference": "She likes milk.", "answer": "She likes milk."}
            for k, v in override.items():
                if v == "__OMIT__":
                    payload.pop(k, None)      # 显式删掉该字段（测试「缺失」）
                else:
                    payload[k] = v            # 显式写入（包括 None）
            r = alice.req("POST", "/api/submit", payload,
                          headers={"X-CSRF-Token": alice.csrf})
            ok = r.status == 400 and isinstance((r.json() or {}).get("error"), str)
            check(cid, f"submit {label} → 400", ok, f"{r.status} {r.text[:120]}")

        # 413：只发请求头不发 body
        over = ""
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=5)
            s.sendall(b"POST /api/submit HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                      b"Content-Length: 2000000\r\nConnection: close\r\n\r\n")
            over = s.recv(2048).decode("utf-8", "replace")
            s.close()
        except Exception as e:
            over = f"ERR {e}"
        check("K10-12", "请求体 >1MB → 413", over.startswith("HTTP/1.0 413")
              or over.startswith("HTTP/1.1 413"), over[:80])

        # 口语接口参数
        r = alice.post("/api/dialogue/start", {"scene": "Hack", "level": 1})
        check("K10-13a", "dialogue/start 未知场景 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/start", {"scene": "Greeting", "level": 99})
        check("K10-13b", "dialogue/start level=99 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/start", {"scene": "Greeting", "level": "x"})
        check("K10-13c", "dialogue/start level='x' → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/message", {"session_id": "abc", "text": "hi"})
        check("K10-14a", "dialogue/message session_id='abc' → 400", r.status == 400,
              f"{r.status} {r.text[:100]}")
        r = alice.post("/api/dialogue/message", {"session_id": 999999, "text": "hi"})
        check("K10-14b", "dialogue/message 会话不存在 → 404", r.status == 404,
              f"{r.status} {r.text[:100]}")
        r = alice.post("/api/dialogue/message", {"session_id": 1, "text": "   "})
        check("K10-14c", "dialogue/message 空文本 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/message", {"session_id": 1, "text": 123})
        check("K10-14d", "dialogue/message text=数字 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/message", {"session_id": 1, "text": "hi", "signals": "bad"})
        check("K10-14e", "dialogue/message signals 非对象 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/end", {"session_id": 999999})
        check("K10-15", "dialogue/end 不存在会话 → 404", r.status == 404, f"{r.status}")
        r = alice.post("/api/dialogue/tts", {"text": "   "})
        check("K10-16a", "tts 空文本 → 400（不再调用合成）", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/tts", {"text": "x" * 600})
        check("K10-16b", "tts 文本超长 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/dialogue/tts", {"text": "hello", "rate": 10})
        check("K10-16c", "tts rate 越界 → 400", r.status == 400, f"{r.status}")

        for q, label in [("minutes=-5", "负数"), ("minutes=abc", "非数字"),
                         ("minutes=999", "过大"), ("minutes=1", "过小")]:
            r = alice.req("GET", "/api/coach/plan?" + q)
            check(f"K10-17-{label}", f"plan {q} → 400", r.status == 400,
                  f"{r.status} {r.text[:100]}")
        r = alice.post("/api/mark_reviewed", {"error_id": "1 OR 1=1"})
        check("K10-18a", "mark_reviewed error_id='1 OR 1=1' → 400（不是 500/断连）",
              r.status == 400, f"{r.status} {r.text[:120]}")
        r = alice.post("/api/mark_reviewed", {"error_id": 0})
        check("K10-18b", "mark_reviewed error_id=0 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/coach/advice", {"question": 123})
        check("K10-19a", "coach/advice question 非字符串 → 400", r.status == 400, f"{r.status}")
        r = alice.post("/api/coach/advice", {"question": "x" * 3000})
        check("K10-19b", "coach/advice 问题超长 → 400", r.status == 400, f"{r.status}")
        r = alice.req("GET", "/api/does_not_exist")
        check("K10-20a", "未知 GET API → 404 JSON", r.status == 404, f"{r.status}")
        r = alice.post("/api/does_not_exist", {})
        check("K10-20b", "未知 POST API（带 CSRF）→ 404 JSON", r.status == 404, f"{r.status}")

        mid = alice.req("GET", "/api/stats").json()
        check("K10-21", "全部非法输入之后：练习记录数不变、无垃圾数据",
              mid["total"] == before["total"] and mid["error_bank_count"] == before["error_bank_count"],
              f"total {before['total']}->{mid['total']}, eb {before['error_bank_count']}->{mid['error_bank_count']}")

        # 500 脱敏 + 异常后服务仍可写（构造一个 sqlite 无法编码的代理字符触发内部异常）
        r = alice.req("POST", "/api/submit",
                      raw='{"mode":"sentence","question":"q","reference":"She likes milk.",'
                          '"answer":"She likes milk. \\ud800"}'.encode("utf-8"),
                      headers={"X-CSRF-Token": alice.csrf})
        body = r.text
        check("K10-22", "内部异常 → 500 统一文案，不泄露堆栈/异常类名",
              r.status == 500 and (r.json() or {}).get("error") == "服务器内部错误，请稍后重试"
              and "Traceback" not in body and "UnicodeEncodeError" not in body,
              f"{r.status} {body[:160]}")
        t0 = time.monotonic()
        r2 = valid_submit(alice, answer="She likes milk.", question="她喜欢牛奶。",
                          reference="She likes milk.")
        dt = time.monotonic() - t0
        after500 = alice.req("GET", "/api/stats").json()
        check("K02-01", "500 异常后立即正常提交 → 200 且 <1 秒（连接已回滚关闭，不锁库）",
              r2.status == 200 and dt < 1.0
              and after500["total"] == mid["total"] + 1,
              f"status={r2.status} elapsed={dt:.3f}s total={after500['total']}")
        log_text = open(server_log, encoding="utf-8", errors="replace").read()
        check("K10-23", "异常堆栈只写服务端日志，不出现在响应中",
              "Traceback" in log_text and "UnicodeEncodeError" in log_text, "log checked")

        # =====================================================================
        # F. 口语对话（K-05 / K-06 端到端）
        # =====================================================================
        print("\n=== F. 口语对话 ===")
        r = alice.post("/api/dialogue/start", {"scene": "Daily Life", "level": 1})
        sd = r.json() or {}
        sid = sd.get("session_id")
        opening = sd.get("ai_question", "")
        check("K05-01", "开始口语对话 → 200 / session_id / 开场白 / 本地模板 used_llm=False",
              r.status == 200 and isinstance(sid, int) and opening and sd.get("used_llm") is False,
              r.text[:140])

        msgs = [
            ("I like apples.", ""),
            ("She drinking milk every morning.", "She is drinking milk every morning."),
            ("I goes to school yesterday.", "I went to school yesterday."),
            ("Hello, I am fine.", ""),
            ("I go to home now.", "I go home now."),
            ("He don't like apples.", "He doesn't like apples."),
            ("She drinks milks every morning.", "She drinks milk every morning."),
            ("听不懂", ""),
        ]
        ai_texts = [opening]
        corr_ok, corr_detail = True, []
        for txt, want_corr in msgs:
            rr = alice.post("/api/dialogue/message",
                            {"session_id": sid, "text": txt, "signals": {}})
            dd = rr.json() or {}
            if rr.status != 200 or not dd.get("ai_reply"):
                corr_ok = False
                corr_detail.append(f"{txt!r}->{rr.status}:{rr.text[:80]}")
                continue
            ai_texts.append(dd["ai_reply"])
            if want_corr and dd.get("correction") != want_corr:
                corr_ok = False
                corr_detail.append(f"{txt!r} 期望={want_corr!r} 实际={dd.get('correction')!r}")
            if want_corr == "" and dd.get("correction") not in ("", None):
                # 仅对明确预期不纠错的句子检查
                if txt in ("I like apples.", "Hello, I am fine.", "听不懂"):
                    corr_ok = False
                    corr_detail.append(f"{txt!r} 不应纠错，实际={dd.get('correction')!r}")
        check("K06-HTTP-01", "8 轮口语消息中纠错 5 例全部正确，正确句/听不懂不误纠",
              corr_ok, "; ".join(corr_detail))

        first8 = ai_texts[:8]
        consecutive = sum(1 for a, b in zip(ai_texts, ai_texts[1:]) if a == b)
        check("K05-02", "9 句 AI 提问（开场+8轮）前 8 句互不重复、全程无连续重复",
              len(set(first8)) == 8 and consecutive == 0,
              f"首8不重复={len(set(first8))}/8 consecutive={consecutive} total_distinct={len(set(ai_texts))}")

        last = alice.post("/api/dialogue/message",
                          {"session_id": sid, "text": "I like apples."}).json() or {}
        check("K05-03", "轮换回绕后仍不连续重复上一句",
              last.get("ai_reply") and last.get("ai_reply") != ai_texts[-1],
              f"prev={ai_texts[-1]!r} now={last.get('ai_reply')!r}")

        wp = (alice.req("GET", "/api/dialogue/weak_points").json() or {}).get("items", [])
        allowed = {"be 动词", "主谓一致", "可数/不可数", "want 用法", "let 用法", "时态",
                   "介词", "副词语序", "动词形式", "表达"}
        pts = {w["point"] for w in wp}
        check("P1-08", "薄弱点标签干净（来自纠错说明映射，不是乱码片段）",
              bool(wp) and pts.issubset(allowed),
              f"points={sorted(pts)}")

        r = alice.post("/api/dialogue/end", {"session_id": sid})
        rep = r.json() or {}
        check("F-01", "结束对话生成报告 → 200：total_turns/correction_count/suggestion",
              r.status == 200 and rep.get("total_turns") == 10
              and rep.get("correction_count") == 5 and rep.get("not_understood_count") == 1
              and isinstance(rep.get("suggestion"), str) and "本次" in rep.get("suggestion", ""),
              {k: rep.get(k) for k in ("total_turns", "correction_count",
                                       "not_understood_count", "suggestion")})
        sl = (alice.req("GET", "/api/dialogue/sessions").json() or {}).get("items", [])
        hit = [s for s in sl if s["id"] == sid]
        check("F-02", "会话已标记结束 ended=1 并保存建议", bool(hit) and hit[0]["ended"] == 1,
              hit[:1])

        # =====================================================================
        # G. 学习教练 / 报告（K-09）
        # =====================================================================
        print("\n=== G. 学习教练与报告 ===")
        for p, cid in [("/api/coach/summary", "G-01"), ("/api/coach/abilities", "G-02"),
                       ("/api/coach/review", "G-03"), ("/api/coach/weekly", "G-04")]:
            rr = alice.req("GET", p)
            check(cid, f"{p} → 200 JSON", rr.status == 200 and isinstance(rr.json(), dict),
                  f"{rr.status}")
        pl = alice.req("GET", "/api/coach/plan").json() or {}
        tasks = pl.get("tasks", [])
        check("G-05", "默认计划 20 分钟且各任务分钟之和 == total_minutes",
              pl.get("total_minutes") == 20 and sum(t["minutes"] for t in tasks) == 20,
              f"total={pl.get('total_minutes')} sum={sum(t['minutes'] for t in tasks)}")
        pl30 = alice.req("GET", "/api/coach/plan?minutes=30").json() or {}
        check("K10-24", "plan?minutes=30 → 200 且 total_minutes == 30",
              pl30.get("total_minutes") == 30
              and sum(t["minutes"] for t in pl30.get("tasks", [])) == 30,
              f"total={pl30.get('total_minutes')}")

        ex = alice.req("GET", "/api/coach/export")
        report = (ex.json() or {}).get("report", "")
        no_json = ("{" not in report and "}" not in report
                   and '"practice_count"' not in report and "见明细" not in report)
        has_parts = all(k in report for k in ("# 英语学习成长报告", "## 一、数据总览",
                                              "## 二、四项能力评估", "## 三、本周报告",
                                              "完成题目：", "周环比：", "## 四、待复习",
                                              "## 五、下周重点"))
        check("K09-01", "导出报告为纯文字 Markdown（无原始 JSON/花括号），结构完整",
              ex.status == 200 and no_json and has_parts,
              f"len={len(report)} no_json={no_json} has_parts={has_parts}")
        check("K09-02", "导出报告含「本周报告」文字行与环比（完成题目/正确率/口语次数）",
              "完成题目：" in report and "造句正确率：" in report
              and "周环比：" in report and "口语训练：" in report,
              report[report.find("## 三、本周报告"):report.find("## 三、本周报告") + 260])

        r = alice.post("/api/coach/advice", {"question": "我最近有什么进步？"})
        ans = (r.json() or {}).get("answer", "")
        check("G-06", "AI 顾问提问 → 200 且给文字回答",
              r.status == 200 and isinstance(ans, str) and len(ans) > 5, ans[:80])

        # =====================================================================
        # H. 并发写入（HTTP 层）
        # =====================================================================
        print("\n=== H. 并发写入 ===")
        before = alice.req("GET", "/api/stats").json()
        import threading
        n_threads, per = 6, 5
        res = {"ok": 0, "bad": []}
        lk = threading.Lock()

        def worker(tid):
            c = Client(port)
            c.cookie = alice.cookie
            c.csrf = alice.csrf
            for i in range(per):
                try:
                    rr = valid_submit(c, answer="She drinks milk every morning.")
                    if rr.status == 200 and (rr.json() or {}).get("correct") is True:
                        with lk:
                            res["ok"] += 1
                    else:
                        with lk:
                            res["bad"].append(f"t{tid}-{i}->{rr.status}:{rr.text[:60]}")
                except Exception as e:
                    with lk:
                        res["bad"].append(f"t{tid}-{i}:{type(e).__name__}:{e}")

        t0 = time.monotonic()
        ths = [threading.Thread(target=worker, args=(t,)) for t in range(n_threads)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        dt = time.monotonic() - t0
        after = alice.req("GET", "/api/stats").json()
        check("K02-02", f"{n_threads} 线程×{per} 并发提交全部 200，记录数准确，无锁超时",
              res["ok"] == n_threads * per and not res["bad"]
              and after["total"] == before["total"] + n_threads * per and dt < 15,
              f"ok={res['ok']}/{n_threads * per} 耗时={dt:.2f}s bad={res['bad'][:2]}")

        # 服务端空闲时无残留数据库句柄
        n_handles = lsof_db_count(proc.pid)
        check("K02-03", "服务端空闲时 lsof 无残留 study.db 打开句柄", n_handles == 0,
              f"handles={n_handles}")

        # =====================================================================
        # I. 退出 / 会话失效 / 服务重启（K-01）
        # =====================================================================
        print("\n=== I. 退出、会话过期与服务重启（K-01）===")
        r = alice.req("GET", "/api/auth/logout")
        check("K01-17", "GET /api/auth/logout → 405（退出必须 POST + CSRF）",
              r.status == 405, f"{r.status} {r.text[:100]}")
        r = alice.req("POST", "/api/auth/logout", {})
        check("K01-18", "无 CSRF 的 POST logout → 403，会话仍有效",
              r.status == 403 and alice.req("GET", "/api/stats").status == 200,
              f"{r.status} {r.text[:100]}")
        r = alice.post("/api/auth/logout", {})
        sc = r.header("set-cookie")
        check("K01-19", "带 CSRF 退出 → 200 + 清除 Cookie（Max-Age=0）",
              r.status == 200 and (r.json() or {}).get("ok") is True
              and "session=;" in sc and "Max-Age=0" in sc, f"{r.status} set-cookie={sc!r}")
        old_cookie = alice.cookie
        alice.cookie = None
        alice.csrf = None
        r = alice.req("GET", "/app", cookie=old_cookie)
        check("K01-20", "退出后旧 Cookie 访问 /app → 302 登录页并提示过期",
              r.status == 302 and r.header("location") == "/login?next=%2Fapp&expired=1",
              f"{r.status} loc={r.header('location')!r}")
        r = alice.req("GET", "/api/auth/csrf", cookie=old_cookie)
        check("K01-21", "退出后旧 Cookie 取 token → 401", r.status == 401, f"{r.status}")
        st = alice.req("GET", "/api/auth/status", cookie=old_cookie).json() or {}
        check("K01-22", "退出后 /api/auth/status → authenticated=False",
              st.get("authenticated") is False, st)

        # 重新登录
        r = alice.login()
        check("K01-23", "退出后重新登录 → 200 且拿到新会话与新 token",
              r.status == 200 and alice.cookie and alice.cookie != old_cookie
              and alice.csrf and alice.csrf != carol.csrf, f"status={r.status}")
        r = valid_submit(alice, answer="She likes milk.", question="她喜欢牛奶。",
                         reference="She likes milk.")
        check("K01-24", "重新登录后提交造句 → 200", r.status == 200, f"status={r.status}")

        # 服务重启：内存会话全部失效，旧 Cookie 必须被引导回登录页
        saved_cookie = alice.cookie
        saved_csrf = alice.csrf
        stop_server(proc)
        proc = start_server(sa_dir, port, env, server_log)
        r = anon.req("GET", "/api/health")
        check("K01-25", "服务重启后 /api/health → 200", r.status == 200, f"{r.status}")
        r = anon.req("GET", "/app", cookie=saved_cookie)
        check("K01-26", "重启后旧 Cookie 访问 /app → 302 /login?next=%2Fapp&expired=1",
              r.status == 302 and r.header("location") == "/login?next=%2Fapp&expired=1",
              f"{r.status} loc={r.header('location')!r}")
        r = anon.req("GET", "/api/stats", cookie=saved_cookie)
        check("K01-27", "重启后旧 Cookie 调私人 API → 401 JSON",
              r.status == 401 and (r.json() or {}).get("error") == "unauthorized",
              f"{r.status} {r.text[:100]}")
        r = anon.req("GET", "/api/auth/csrf", cookie=saved_cookie)
        check("K01-28", "重启后旧 Cookie 取 token → 401", r.status == 401, f"{r.status}")
        st = anon.req("GET", "/api/auth/status", cookie=saved_cookie).json() or {}
        check("K01-29", "重启后 /api/auth/status → authenticated=False",
              st.get("authenticated") is False, st)

        # 重新登录后完整流程可用
        dave = Client(port)
        dave.login()
        r = dave.req("GET", "/app")
        check("K01-30", "重启后重新登录 → /app 200", r.status == 200 and "<html" in r.text.lower(),
              f"{r.status}")
        r = valid_submit(dave, answer="She drinks milk every morning.")
        check("K01-31", "重启后重新登录 → 提交造句 200", r.status == 200
              and (r.json() or {}).get("correct") is True, f"{r.status}")

        # 暴力破解限流（用独立用户名，避免影响 admin）
        codes = []
        for i in range(6):
            rr = anon.login(username="intruder", password="nope%d" % i)
            codes.append((rr.status, (rr.json() or {}).get("error", "")))
        check("K01-32", "登录限流：同一用户名连续失败 5 次后第 6 次被拒绝并提示稍后再试",
              len(codes) == 6 and "尝试次数过多" in codes[5][1],
              codes[-1])

        # 服务端最终无残留句柄
        time.sleep(0.2)
        n_handles = lsof_db_count(proc.pid)
        check("K02-04", "全部测试结束时服务端 lsof 无残留 study.db 打开句柄", n_handles == 0,
              f"handles={n_handles}")

        # =====================================================================
        # J. 临时库最终核对
        # =====================================================================
        print("\n=== J. 临时库记录核对 ===")
        stop_server(proc)
        proc = None
        dbp = os.path.join(sa_dir, "study.db")
        con = sqlite3.connect(dbp)
        con.row_factory = sqlite3.Row
        counts = {t: con.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
                  for t in ("practice_records", "error_bank", "dialogue_sessions",
                            "dialogue_turns", "weak_points")}
        ic = con.execute("PRAGMA integrity_check").fetchone()[0]
        eb_review = con.execute("SELECT MAX(review_count) m FROM error_bank").fetchone()["m"]
        con.close()
        # 用登录客户端最后一次会话核对 /api/stats 与 DB 一致（重启后 dave 提交 1 条）
        api_expected = after["total"] + 1 + 1   # 并发后 + K01-24 重登提交 + K01-31 重启后提交
        check("J-01", "临时库 integrity_check=ok，practice_records 计数与服务端统计一致",
              ic == "ok" and counts["practice_records"] == api_expected,
              f"integrity={ic} counts={counts} expected={api_expected}")
        check("J-02", "临时库：error_bank=2 且 review_count 最大为 2（复习记录保留）",
              counts["error_bank"] == 2 and eb_review == 2,
              f"error_bank={counts['error_bank']} max_review={eb_review}")
        check("J-03", "临时库：口语 1 次会话 / 10 轮对话 / 薄弱点 >=4 类",
              counts["dialogue_sessions"] == 1 and counts["dialogue_turns"] == 10
              and counts["weak_points"] >= 4, counts)

        # 拷贝服务端日志
        try:
            shutil.copy(server_log, os.path.join(RESULTS_DIR, "server_v101.log"))
        except Exception as e:
            print("复制日志失败:", e)

    except Exception as e:
        import traceback
        traceback.print_exc()
        check("HARNESS", "测试脚本异常终止", False, f"{type(e).__name__}: {e}")
    finally:
        if proc:
            stop_server(proc)
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            print("已清理临时目录:", tmp)
        except Exception:
            pass

    passed = sum(1 for c in CASES if c["ok"])
    total = len(CASES)
    print("\n" + "=" * 70)
    print(f"回归测试合计：{passed}/{total} 通过，{total - passed} 失败")
    out = {"time": datetime.now().isoformat(timespec="seconds"),
           "passed": passed, "total": total, "cases": CASES}
    with open(os.path.join(RESULTS_DIR, "regression_v101.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("结果已写入:", os.path.join(RESULTS_DIR, "regression_v101.json"))
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
