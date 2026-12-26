# -*- coding: utf-8 -*-
"""
English Agent V1.1 安全收尾验证（K-11 / K-12 / K-14），独立临时副本，绝不触碰真实数据。

用法：
    python3 tests/security_hardening_v11.py

覆盖：
  1. 纯函数单测：server.resolve_client_ip 各种组合（默认不信任 / 可信代理 / 非法头 / IPv4 映射）
  2. 纯函数单测：auth 限流（同 IP+用户名 5 次锁定；同 IP 跨用户名 20 次全局锁定；成功清零）
  3. HTTP：所有响应带 K-12 安全响应头；CSP 内容；本地 http 无 HSTS；HTTPS 模式有 HSTS + Secure Cookie
  4. HTTP：K-11 伪造 CF-Connecting-IP / X-Forwarded-For 不生效；TRUST_PROXY=1 且 loopback 可信时按头分桶；
          信任开关打开但直连对端不在 TRUSTED_PROXIES 时仍忽略头；非法代理头回落对端 IP
  5. 静态扫描：真实 HTML 无内联 <script> / 内联事件属性；JS 无 eval / new Function；dialogue.js 无 onclick="
  6. K-14：旧临时文件清理、新文件保留、在用文件保留、无关文件/符号链接/目录不碰、真实 say 合成无残留、
          并发合成 + 清理不删在用文件、--cleanup CLI、/api/dialogue/tts 空文本 400 与正常请求无残留
  7. 结束时核对真实 study.db 与知识库 SHA256 未变
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import regression_v101 as R  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")
REAL_SA = os.path.join(ROOT, "Sentence_Agent")
REAL_DB = os.path.join(REAL_SA, "study.db")
REAL_KB = os.path.join(ROOT, "English_Agent", "data")

CASES = []


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:800]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_real_data():
    out = {"study.db": sha256(REAL_DB)}
    for fn in sorted(os.listdir(REAL_KB)):
        if fn.endswith(".json"):
            out["data/" + fn] = sha256(os.path.join(REAL_KB, fn))
    return out


def run_unit_checks(sa_dir, pw_hash):
    """在独立子进程里导入临时副本的 server / auth 做纯函数单测。"""
    env = R.server_env(pw_hash)
    env.pop("TRUST_PROXY", None)
    env.pop("TRUSTED_PROXIES", None)
    code = r'''
import json, os, sys
sys.path.insert(0, os.getcwd())
import server, auth

r = {}
# ---- resolve_client_ip ----
r["u01_default_ignores_header"] = server.resolve_client_ip(
    "203.0.113.9", "1.2.3.4", trust_proxy=False, trusted_proxies={"127.0.0.1"})
r["u02_trust_on_peer_untrusted"] = server.resolve_client_ip(
    "203.0.113.9", "1.2.3.4", trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u03_trust_on_loopback_uses_header"] = server.resolve_client_ip(
    "127.0.0.1", "198.51.100.7", trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u04_ipv4_mapped_peer"] = server.resolve_client_ip(
    "::ffff:127.0.0.1", "198.51.100.8", trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u05_ipv4_mapped_header"] = server.resolve_client_ip(
    "127.0.0.1", "::ffff:198.51.100.9", trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u06_bad_header_text"] = server.resolve_client_ip(
    "127.0.0.1", "not-an-ip", trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u07_bad_header_multi"] = server.resolve_client_ip(
    "127.0.0.1", "1.2.3.4, 5.6.7.8", trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u08_bad_header_long"] = server.resolve_client_ip(
    "127.0.0.1", "1" * 100, trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u09_empty_header"] = server.resolve_client_ip(
    "127.0.0.1", "", trust_proxy=True, trusted_proxies={"127.0.0.1"})
r["u10_module_default_trust_off"] = server.TRUST_PROXY
r["u11_untrusted_peer_bad_header"] = server.resolve_client_ip(
    "203.0.113.9", "garbage", trust_proxy=True, trusted_proxies={"127.0.0.1"})

# ---- auth 限流 ----
auth._fail_records.clear(); auth._ip_fail_records.clear()
for _ in range(5):
    auth.record_failure("10.0.0.1", "admin")
r["a01_pair_limited_after_5"] = auth.is_rate_limited("10.0.0.1", "admin")
r["a02_pair_other_user_not_limited"] = not auth.is_rate_limited("10.0.0.1", "other")
r["a03_other_ip_not_limited"] = not auth.is_rate_limited("10.0.0.2", "admin")
auth.clear_failures("10.0.0.1", "admin")
r["a04_clear_resets"] = not auth.is_rate_limited("10.0.0.1", "admin")
auth.is_rate_limited("10.0.0.1", "admin")  # prune check

auth._fail_records.clear(); auth._ip_fail_records.clear()
for i in range(20):
    auth.record_failure("10.0.0.9", "user%d" % i)
r["a05_ip_global_limited_after_20"] = auth.is_rate_limited("10.0.0.9", "brand-new-user")
r["a06_ip_global_flag"] = auth.is_ip_rate_limited("10.0.0.9")
r["a07_other_ip_unaffected"] = not auth.is_rate_limited("10.0.0.10", "brand-new-user")
auth.clear_failures("10.0.0.9", "x")
r["a08_clear_resets_ip_counter"] = not auth.is_ip_rate_limited("10.0.0.9")

auth._fail_records.clear(); auth._ip_fail_records.clear()
for i in range(19):
    auth.record_failure("10.0.0.11", "u%d" % i)
r["a09_ip_19_not_limited"] = not auth.is_rate_limited("10.0.0.11", "new")
auth.record_failure("10.0.0.11", "u19")
r["a10_ip_20_limited"] = auth.is_rate_limited("10.0.0.11", "new")
print(json.dumps(r, ensure_ascii=False))
'''
    p = subprocess.run([sys.executable, "-c", code], cwd=sa_dir, env=env,
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return None, p.stderr[-800:]
    line = p.stdout.strip().splitlines()[-1]
    return json.loads(line), ""


def cc(a, b):
    return a == b


CSP_DIRECTIVES = [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "media-src 'self' data: blob:",
    "connect-src 'self'",
    "font-src 'self' data:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
]


def security_header_problems(resp, expect_hsts=False):
    problems = []
    if resp.header("x-content-type-options").lower() != "nosniff":
        problems.append("X-Content-Type-Options=" + resp.header("x-content-type-options"))
    if resp.header("x-frame-options").upper() != "DENY":
        problems.append("X-Frame-Options=" + resp.header("x-frame-options"))
    if resp.header("referrer-policy") != "no-referrer":
        problems.append("Referrer-Policy=" + resp.header("referrer-policy"))
    csp = resp.header("content-security-policy")
    for d in CSP_DIRECTIVES:
        if d not in csp:
            problems.append("CSP缺少: " + d)
    if "script-src 'self' 'unsafe-inline'" in csp or "script-src *" in csp:
        problems.append("CSP script-src 过宽")
    if "*" in csp.replace("'self'", ""):
        problems.append("CSP 含通配符 *")
    pp = resp.header("permissions-policy")
    for d in ["microphone=(self)", "camera=()", "geolocation=()"]:
        if d not in pp:
            problems.append("Permissions-Policy缺少: " + d)
    if resp.header("cross-origin-opener-policy") != "same-origin":
        problems.append("COOP=" + resp.header("cross-origin-opener-policy"))
    if resp.header("cross-origin-resource-policy") != "same-origin":
        problems.append("CORP=" + resp.header("cross-origin-resource-policy"))
    hsts = resp.header("strict-transport-security")
    if expect_hsts and "max-age=" not in hsts:
        problems.append("缺少HSTS")
    if not expect_hsts and hsts:
        problems.append("本地http不应下发HSTS: " + hsts)
    return problems


def static_scan(sa_dir):
    static = os.path.join(sa_dir, "static")
    html_files = sorted(f for f in os.listdir(static) if f.endswith(".html"))
    js_files = sorted(f for f in os.listdir(static) if f.endswith(".js"))
    res = {"html_count": len(html_files), "js_count": len(js_files),
           "inline_script": [], "inline_handler_html": [], "eval_fn": [], "onclick_js": []}
    for fn in html_files:
        s = open(os.path.join(static, fn), encoding="utf-8").read()
        if re.search(r"<script(?![^>]*\bsrc\s*=)[^>]*>", s, re.I):
            res["inline_script"].append(fn)
        for m in re.finditer(r"\son[a-z]+\s*=\s*[\"']", s, re.I):
            res["inline_handler_html"].append(fn + ":" + m.group(0).strip())
    for fn in js_files:
        s = open(os.path.join(static, fn), encoding="utf-8").read()
        if re.search(r"\beval\s*\(|new\s+Function\s*\(", s):
            res["eval_fn"].append(fn)
        if 'onclick="' in s or "onclick='" in s:
            res["onclick_js"].append(fn)
    return res


def is_ratelimited(resp):
    """限流响应：沿用现有登录逻辑（401 + 明确中文提示「尝试次数过多」），仅来源判定加固。"""
    j = resp.json() or {}
    return resp.status == 401 and "尝试次数过多" in str(j.get("error", ""))


def stop_quiet(proc):
    if proc:
        R.stop_server(proc)


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    real_before = snapshot_real_data()
    tmp = tempfile.mkdtemp(prefix="ea_v11_sec_")
    servers = []
    proc = None
    try:
        assert not os.path.realpath(tmp).startswith(os.path.realpath(ROOT))
        R.copy_tree(tmp)
        sa_dir = os.path.join(tmp, "Sentence_Agent")
        pw_hash = R.make_password_hash(sa_dir)

        # ================= 1. 纯函数单测 =================
        unit, err = run_unit_checks(sa_dir, pw_hash)
        check("K11-U00", "纯函数单测子进程正常返回", unit is not None, err)
        if unit:
            check("K11-U01", "默认关闭信任：带任意 CF-Connecting-IP 仍返回直连对端 IP",
                  unit["u01_default_ignores_header"] == "203.0.113.9", unit["u01_default_ignores_header"])
            check("K11-U02", "TRUST 开启但直连对端不在可信列表：忽略 CF-Connecting-IP",
                  unit["u02_trust_on_peer_untrusted"] == "203.0.113.9", unit["u02_trust_on_peer_untrusted"])
            check("K11-U03", "TRUST 开启且对端为可信回环：采用合法 CF-Connecting-IP",
                  unit["u03_trust_on_loopback_uses_header"] == "198.51.100.7", unit["u03_trust_on_loopback_uses_header"])
            check("K11-U04", "对端 ::ffff:127.0.0.1 映射后仍识别为可信回环",
                  unit["u04_ipv4_mapped_peer"] == "198.51.100.8", unit["u04_ipv4_mapped_peer"])
            check("K11-U05", "代理头为 ::ffff:198.51.100.9 规范化为 IPv4",
                  unit["u05_ipv4_mapped_header"] == "198.51.100.9", unit["u05_ipv4_mapped_header"])
            check("K11-U06", "代理头非 IP 文本 → 回落直连对端",
                  unit["u06_bad_header_text"] == "127.0.0.1", unit["u06_bad_header_text"])
            check("K11-U07", "代理头多值（逗号）→ 回落直连对端",
                  unit["u07_bad_header_multi"] == "127.0.0.1", unit["u07_bad_header_multi"])
            check("K11-U08", "代理头超长 → 回落直连对端",
                  unit["u08_bad_header_long"] == "127.0.0.1", unit["u08_bad_header_long"])
            check("K11-U09", "代理头为空 → 回落直连对端",
                  unit["u09_empty_header"] == "127.0.0.1", unit["u09_empty_header"])
            check("K11-U10", "模块默认 TRUST_PROXY=False（默认不信任任何代理头）",
                  unit["u10_module_default_trust_off"] is False, unit["u10_module_default_trust_off"])
            check("K11-U11", "对端不可信且头非法 → 仍返回对端 IP",
                  unit["u11_untrusted_peer_bad_header"] == "203.0.113.9", unit["u11_untrusted_peer_bad_header"])
            check("K11-U12", "auth：同 IP+用户名 5 次失败后锁定", unit["a01_pair_limited_after_5"] is True, unit)
            check("K11-U13", "auth：同 IP 其他用户名不受该用户名锁定影响", unit["a02_pair_other_user_not_limited"] is True, unit)
            check("K11-U14", "auth：其他 IP 不受影响", unit["a03_other_ip_not_limited"] is True, unit)
            check("K11-U15", "auth：登录成功 clear_failures 后解除锁定", unit["a04_clear_resets"] is True, unit)
            check("K11-U16", "auth：同 IP 换用户名累计 20 次失败 → 该 IP 全局限流",
                  unit["a05_ip_global_limited_after_20"] is True and unit["a06_ip_global_flag"] is True, unit)
            check("K11-U17", "auth：IP 全局限流不影响其他 IP", unit["a07_other_ip_unaffected"] is True, unit)
            check("K11-U18", "auth：成功登录清空该 IP 全局计数", unit["a08_clear_resets_ip_counter"] is True, unit)
            check("K11-U19", "auth：IP 全局 19 次不锁、第 20 次锁",
                  unit["a09_ip_19_not_limited"] is True and unit["a10_ip_20_limited"] is True, unit)

        # ================= 2. 静态扫描（CSP 兼容前提） =================
        scan = static_scan(sa_dir)
        check("K12-S01", "真实 HTML 无内联 <script>（全部为同源外部脚本）",
              len(scan["inline_script"]) == 0, scan["inline_script"])
        check("K12-S02", "真实 HTML 无内联 on* 事件属性", len(scan["inline_handler_html"]) == 0, scan["inline_handler_html"])
        check("K12-S03", "真实 JS 无 eval / new Function", len(scan["eval_fn"]) == 0, scan["eval_fn"])
        check("K12-S04", "真实 JS 无内联 onclick= 字符串（已改为事件监听）",
              len(scan["onclick_js"]) == 0, scan["onclick_js"])

        # ================= 3. 默认模式下：安全头 + K-11 伪造头无效 =================
        port = R.free_port()
        env = R.server_env(pw_hash)
        env.pop("TRUST_PROXY", None)
        env.pop("TRUSTED_PROXIES", None)
        log1 = os.path.join(tmp, "server_default.log")
        proc = R.start_server(sa_dir, port, env, log1)
        servers.append(proc)
        anon = R.Client(port)

        endpoints = [
            ("GET", "/api/health", "200 JSON health"),
            ("GET", "/", "200 首页 HTML"),
            ("GET", "/login", "200 登录页 HTML"),
            ("GET", "/static/style.css", "200 静态 CSS"),
            ("GET", "/static/app.js", "200 静态 JS"),
            ("GET", "/api/stats", "401 未登录 JSON"),
            ("GET", "/app", "302 未登录跳转"),
            ("GET", "/no-such-page", "404"),
            ("GET", "/api/auth/logout", "405"),
        ]
        for method, path, label in endpoints:
            r = anon.req(method, path)
            probs = security_header_problems(r, expect_hsts=False)
            check("K12-H%02d" % (endpoints.index((method, path, label)) + 1),
                  f"{label} 响应带全套安全头且本地无 HSTS（status={r.status}）",
                  r.status in (200, 302, 401, 404, 405) and not probs, probs)

        r = anon.req("GET", "/api/health")
        csp = r.header("content-security-policy")
        check("K12-H10", "CSP 明确禁止内联脚本（script-src 'self' 且无 unsafe-inline）",
              "script-src 'self';" in csp and "script-src 'self' 'unsafe-inline'" not in csp, csp)

        # --- K-11 HTTP：默认模式伪造成不同 CF-Connecting-IP / X-Forwarded-For ---
        statuses = []
        for i in range(5):
            rr = anon.req("POST", "/api/auth/login",
                          {"username": "admin", "password": "definitely-wrong"},
                          headers={"CF-Connecting-IP": f"198.51.100.{i + 1}",
                                   "X-Forwarded-For": f"203.0.113.{i + 1}"})
            statuses.append(rr.status)
        check("K11-H01", "默认模式：5 次错误密码（每次伪造不同 CF/XFF 头）均 401",
              statuses == [401] * 5, statuses)
        rr = anon.req("POST", "/api/auth/login",
                      {"username": "admin", "password": R.TEST_PW},
                      headers={"CF-Connecting-IP": "198.51.100.99",
                               "X-Forwarded-For": "203.0.113.99"})
        check("K11-H02", "默认模式：第 6 次换新伪造头+正确密码仍被限流（401「尝试次数过多」，伪造头无效）",
              is_ratelimited(rr), (rr.status, rr.json()))
        rr = anon.req("POST", "/api/auth/login",
                      {"username": "admin", "password": R.TEST_PW})
        check("K11-H03", "默认模式：不带代理头的正确密码同样被限流（同一真实 IP 桶）",
              is_ratelimited(rr), (rr.status, rr.json()))

        # 其他用户名不在 admin 桶里：仍按正常凭证校验（错误密码 → 401 用户名或密码错误，未被误判限流）
        rr = anon.req("POST", "/api/auth/login", {"username": "someone-else", "password": "wrong"})
        jj = rr.json() or {}
        check("K11-H04", "同 IP 其他用户名不受 admin 桶影响（走正常校验，非限流提示）",
              rr.status == 401 and "用户名或密码错误" in str(jj.get("error", "")), (rr.status, jj))

        # ================= 4. 场景 B：同 IP 轮换用户名 20 次 → IP 全局限流 =================
        stop_quiet(proc); servers.remove(proc)
        port = R.free_port()
        proc = R.start_server(sa_dir, port, env, os.path.join(tmp, "server_b.log"))
        servers.append(proc)
        c = R.Client(port)
        ok_fail = True
        for i in range(20):
            rr = c.req("POST", "/api/auth/login", {"username": f"rot{i}", "password": "wrong-pw"},
                       headers={"CF-Connecting-IP": f"203.0.113.{i + 1}"})
            if rr.status != 401:
                ok_fail = False
                break
        check("K11-H05", "同 IP 轮换 20 个用户名 + 每次换伪造头：前 20 次均 401",
              ok_fail, f"第 {i + 1} 次 status={rr.status}")
        rr = c.req("POST", "/api/auth/login", {"username": "admin", "password": R.TEST_PW},
                   headers={"CF-Connecting-IP": "203.0.113.200"})
        check("K11-H06", "轮换用户名失败 20 次后，正确密码也被限流（IP 全局限流生效）",
              is_ratelimited(rr), (rr.status, rr.json()))
        stop_quiet(proc); servers.remove(proc)

        # ================= 5. 场景 C：TRUST_PROXY=1 + 可信回环 =================
        port = R.free_port()
        env_c = R.server_env(pw_hash)
        env_c.update({"TRUST_PROXY": "1", "TRUSTED_PROXIES": "127.0.0.1,::1"})
        proc = R.start_server(sa_dir, port, env_c, os.path.join(tmp, "server_c.log"))
        servers.append(proc)
        c = R.Client(port)
        st = []
        for i in range(5):
            rr = c.req("POST", "/api/auth/login", {"username": "admin", "password": "wrong-pw"},
                       headers={"CF-Connecting-IP": "203.0.113.50"})
            st.append(rr.status)
        rr = c.req("POST", "/api/auth/login", {"username": "admin", "password": R.TEST_PW},
                   headers={"CF-Connecting-IP": "203.0.113.50"})
        check("K11-H07", "可信代理模式：同一 CF-Connecting-IP 5 次失败后同头正确密码 → 被限流",
              st == [401] * 5 and is_ratelimited(rr), (st, rr.status, rr.json()))
        rr = c.req("POST", "/api/auth/login", {"username": "admin", "password": R.TEST_PW},
                   headers={"CF-Connecting-IP": "203.0.113.51"})
        jj = rr.json() or {}
        check("K11-H08", "可信代理模式：换一个合法 CF-Connecting-IP + 正确密码 → 200（按代理头分桶）",
              rr.status == 200 and jj.get("ok") is True, (rr.status, jj))
        # 非法头 → 回落 127.0.0.1 桶
        st = []
        for i in range(5):
            rr = c.req("POST", "/api/auth/login", {"username": "admin", "password": "wrong-pw"},
                       headers={"CF-Connecting-IP": "not-a-valid-ip"})
            st.append(rr.status)
        rr_no = c.req("POST", "/api/auth/login", {"username": "admin", "password": R.TEST_PW})
        rr_new = c.req("POST", "/api/auth/login", {"username": "admin", "password": R.TEST_PW},
                       headers={"CF-Connecting-IP": "203.0.113.52"})
        check("K11-H09", "可信代理模式：非法代理头回落直连对端 IP（5 次后无头正确密码被限流）",
              st == [401] * 5 and is_ratelimited(rr_no), (st, rr_no.status, rr_no.json()))
        check("K11-H10", "可信代理模式：回落桶被限流时，换合法代理头仍可正常登录",
              rr_new.status == 200, rr_new.status)

        # ================= 6. 场景 D：TRUST_PROXY=1 但对端不在 TRUSTED_PROXIES =================
        stop_quiet(proc); servers.remove(proc)
        port = R.free_port()
        env_d = R.server_env(pw_hash)
        env_d.update({"TRUST_PROXY": "1", "TRUSTED_PROXIES": "10.0.0.1"})
        proc = R.start_server(sa_dir, port, env_d, os.path.join(tmp, "server_d.log"))
        servers.append(proc)
        c = R.Client(port)
        st = []
        for i in range(5):
            rr = c.req("POST", "/api/auth/login", {"username": "admin", "password": "wrong-pw"},
                       headers={"CF-Connecting-IP": "203.0.113.60"})
            st.append(rr.status)
        rr = c.req("POST", "/api/auth/login", {"username": "admin", "password": R.TEST_PW},
                   headers={"CF-Connecting-IP": "203.0.113.61"})
        check("K11-H11", "TRUST 开启但直连对端不在可信列表：仍忽略代理头，按对端 IP 限流",
              st == [401] * 5 and is_ratelimited(rr), (st, rr.status, rr.json()))
        stop_quiet(proc); servers.remove(proc)

        # ================= 7. FORCE_SECURE_COOKIE=1：HSTS + Secure Cookie =================
        port = R.free_port()
        env_s = R.server_env(pw_hash)
        env_s.update({"FORCE_SECURE_COOKIE": "1", "TRUST_PROXY": "1", "TRUSTED_PROXIES": "127.0.0.1,::1"})
        proc = R.start_server(sa_dir, port, env_s, os.path.join(tmp, "server_secure.log"))
        servers.append(proc)
        c = R.Client(port)
        r = c.req("GET", "/api/health")
        probs = security_header_problems(r, expect_hsts=True)
        check("K12-H11", "FORCE_SECURE_COOKIE=1 时额外下发 HSTS 且其余安全头齐全",
              not probs, probs)
        lr = c.req("POST", "/api/auth/login", {"username": "admin", "password": R.TEST_PW})
        sc = lr.header("set-cookie")
        check("K12-H12", "HTTPS 模式登录 Cookie 带 Secure + HttpOnly + SameSite=Lax",
              lr.status == 200 and "Secure" in sc and "HttpOnly" in sc and "SameSite=Lax" in sc,
              (lr.status, sc[:160]))
        stop_quiet(proc); servers.remove(proc)

        # ================= 8. K-14：临时文件清理（模块级测试） =================
        audio_dir = os.path.join(tmp, "k14_audio")
        os.makedirs(audio_dir, exist_ok=True)
        spec = importlib.util.spec_from_file_location("voice_service_v11", os.path.join(sa_dir, "voice_service.py"))
        vs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vs)
        vs.AUDIO_DIR = audio_dir
        vs._active_files.clear()
        vs._last_cleanup = 0.0

        def touch(name, age_hours=0.0, size=1024):
            p = os.path.join(audio_dir, name)
            with open(p, "wb") as f:
                f.write(b"x" * size)
            t = time.time() - age_hours * 3600
            os.utime(p, (t, t))
            return p

        old_aiff = touch("tts_old_aaaa.aiff", 48, 2000)
        old_wav = touch("tts_old_bbbb.wav", 30, 3000)
        new_wav = touch("tts_new_cccc.wav", 0.1, 1500)
        active_old = touch("tts_active_dddd.wav", 48, 1200)
        vs._mark_active(active_old)
        keep_txt = touch("notes.txt", 100)
        keep_mp3 = touch("tts_keep.mp3", 100)
        keep_other = touch("other_old.aiff", 100)
        keep_middle = touch("xtts_old.aiff", 100)
        outside = os.path.join(tmp, "outside_target.aiff")
        with open(outside, "wb") as f:
            f.write(b"y" * 500)
        t_old = time.time() - 48 * 3600
        os.utime(outside, (t_old, t_old))
        link = os.path.join(audio_dir, "tts_link_eeee.aiff")
        os.symlink(outside, link)
        subdir = os.path.join(audio_dir, "tts_dir_ffff.aiff")
        os.makedirs(subdir, exist_ok=True)

        stats = vs.cleanup_audio(24, audio_dir=audio_dir)
        check("K14-U01", "超过 24h 的旧 tts_*.aiff / tts_*.wav 被删除并统计释放字节",
              not os.path.exists(old_aiff) and not os.path.exists(old_wav)
              and stats["deleted"] == 2 and stats["freed_bytes"] == 5000, stats)
        check("K14-U02", "保留期内（新）的 tts_*.wav 不被删除",
              os.path.exists(new_wav), stats)
        check("K14-U03", "正在使用（active）的旧文件不被删除，计入 skipped",
              os.path.exists(active_old) and stats["skipped"] >= 4, stats)
        check("K14-U04", "非 tts 文件 / 非 aiff+wav / 前缀不符的文件不被碰",
              all(os.path.exists(p) for p in (keep_txt, keep_mp3, keep_other, keep_middle)), stats)
        check("K14-U05", "符号链接不跟随也不删除（链接与目标都在）",
              os.path.islink(link) and os.path.exists(outside), stats)
        check("K14-U06", "同名形式的目录不被当成文件删除",
              os.path.isdir(subdir), stats)
        stats2 = vs.cleanup_audio(24, audio_dir=audio_dir)
        check("K14-U07", "再次清理幂等（没有可删文件，不再变化）",
              stats2["deleted"] == 0 and os.path.exists(new_wav) and os.path.exists(active_old), stats2)

        # active 标记解除后可被清理
        os.utime(active_old, (t_old, t_old))
        vs._unmark_active(active_old)
        vs.cleanup_audio(24, audio_dir=audio_dir)
        check("K14-U08", "解除 active 标记且超期后可正常清理",
              not os.path.exists(active_old), os.listdir(audio_dir))

        # 空文本 / 前导横线文本
        before = set(os.listdir(audio_dir))
        b64, err = vs.tts.synthesize_to_base64("")
        after = set(os.listdir(audio_dir))
        check("K14-U09", "空文本合成返回明确错误且不产生文件",
              b64 is None and err == "文本不能为空" and after == before, (b64, err, after - before))
        before = set(os.listdir(audio_dir))
        b64, err = vs.tts.synthesize_to_base64("-v this is text not an option", 170)
        after = set(os.listdir(audio_dir))
        check("K14-U10", "文本以 '-' 开头不会被 say 当成选项；合成成功且无残留",
              b64 is not None and err is None and after == before and b64.startswith("data:audio/"), (err, after - before))

        # 真实 say 合成 → 无残留
        b64, err = vs.tts.synthesize_to_base64("Hello, this is a listening test.", 170)
        leftover = [f for f in os.listdir(audio_dir) if f.startswith("tts_") and f.endswith((".aiff", ".wav")) and os.path.isfile(os.path.join(audio_dir, f))]
        check("K14-U11", "真实 say 合成返回 data:audio 且读完立即删除 aiff/wav（无本次残留）",
              b64 is not None and "base64," in (b64 or "") and err is None
              and set(leftover) <= {"tts_new_cccc.wav", "tts_link_eeee.aiff"}, (err, leftover, len(b64 or "")))

        # synthesize() 返回路径，cleanup(0) 可删
        pth, err = vs.tts.synthesize("Another sample sentence.", 170)
        ok_made = bool(pth and os.path.exists(pth) and err is None)
        st3 = vs.cleanup_audio(0, audio_dir=audio_dir)
        check("K14-U12", "synthesize() 生成文件；cleanup(0) 可清理该文件",
              ok_made and not os.path.exists(pth) and st3["deleted"] >= 1, (ok_made, err, st3))

        # 并发：合成进行中（active）时 cleanup(-1) 不删正在使用的文件
        active_dir = os.path.join(tmp, "k14_active")
        os.makedirs(active_dir, exist_ok=True)
        vs.AUDIO_DIR = active_dir
        ev_made = threading.Event()
        ev_release = threading.Event()
        holder = {}

        def worker():
            p, e = vs.tts._synthesize_raw("This is a long sentence used for concurrency testing. " * 2, 170)
            holder["path"] = p
            holder["err"] = e
            ev_made.set()
            ev_release.wait(15)
            if p and os.path.exists(p):
                with open(p, "rb") as f:
                    holder["bytes"] = len(f.read())
                vs._remove_quiet(p)
                vs._unmark_active(p)
            holder["done"] = True

        th = threading.Thread(target=worker, daemon=True)
        th.start()
        ev_made.wait(20)
        hp = holder.get("path")
        existed_before_cleanup = bool(hp and os.path.exists(hp))
        mid_stats = vs.cleanup_audio(-1, audio_dir=active_dir)  # 保留期为负，任何非 active 文件都会被删
        exists_during = bool(hp and os.path.exists(hp))
        ev_release.set()
        th.join(20)
        check("K14-U13", "并发：合成/读取进行中 cleanup(-1) 不删除在用文件，合成读到的字节完整",
              existed_before_cleanup and exists_during and mid_stats["deleted"] == 0
              and holder.get("bytes", 0) > 0 and holder.get("done") is True
              and not os.listdir(active_dir), (existed_before_cleanup, exists_during, mid_stats, holder.get("bytes"), holder.get("err")))

        # CLI
        cli_dir = os.path.join(tmp, "k14_cli")
        os.makedirs(cli_dir, exist_ok=True)
        c_old = os.path.join(cli_dir, "tts_cli_old.aiff")
        c_new = os.path.join(cli_dir, "tts_cli_new.wav")
        for p, age in ((c_old, 48), (c_new, 0)):
            with open(p, "wb") as f:
                f.write(b"z" * 100)
            tt = time.time() - age * 3600
            os.utime(p, (tt, tt))
        env_cli = dict(os.environ, TTS_AUDIO_DIR=cli_dir)
        pr = subprocess.run([sys.executable, os.path.join(sa_dir, "voice_service.py"), "--cleanup", "24"],
                            cwd=sa_dir, env=env_cli, capture_output=True, text=True, timeout=30)
        try:
            cj = json.loads(pr.stdout.strip().splitlines()[-1])
        except Exception:
            cj = {}
        check("K14-U14", "CLI `--cleanup 24` 输出 JSON 统计并清理旧文件、保留新文件",
              pr.returncode == 0 and cj.get("deleted") == 1 and not os.path.exists(c_old) and os.path.exists(c_new),
              (pr.returncode, pr.stdout[-200:], pr.stderr[-200:]))

        # ================= 9. K-14 HTTP 集成（TTS 接口） =================
        vs.AUDIO_DIR = audio_dir
        port = R.free_port()
        env_h = R.server_env(pw_hash)
        env_h.pop("TRUST_PROXY", None)
        srv_audio = os.path.join(sa_dir, "audio")
        shutil.rmtree(srv_audio, ignore_errors=True)
        proc = R.start_server(sa_dir, port, env_h, os.path.join(tmp, "server_tts.log"))
        servers.append(proc)
        c = R.Client(port)
        lr = c.login()
        check("K14-H00", "临时实例登录成功（TTS 测试前置）", lr.status == 200 and c.csrf, lr.status)
        r = c.post("/api/dialogue/tts", {"text": "", "rate": 170})
        j = r.json() or {}
        check("K14-H01", "POST /api/dialogue/tts 空文本 → 400 明确中文提示",
              r.status == 400 and "文本不能为空" in str(j.get("error", "")), (r.status, j))
        r = c.post("/api/dialogue/tts", {"text": "Hello, nice to meet you.", "rate": 170})
        j = r.json() or {}
        audio_ok = str(j.get("audio", "")).startswith(("data:audio/wav;base64,", "data:audio/aiff;base64,"))
        leftovers = os.listdir(srv_audio) if os.path.isdir(srv_audio) else []
        check("K14-H02", "POST /api/dialogue/tts 正常合成 → 200 返回 data:audio 且临时目录无残留",
              r.status == 200 and audio_ok and not leftovers, (r.status, j.get("error"), leftovers, str(j.get("audio", ""))[:40]))
        r = c.post("/api/dialogue/tts", {"text": "Please speak slowly.", "rate": 120})
        j = r.json() or {}
        leftovers = os.listdir(srv_audio) if os.path.isdir(srv_audio) else []
        check("K14-H03", "慢速（rate=120）合成成功且无残留",
              r.status == 200 and str(j.get("audio", "")).startswith("data:audio/") and not leftovers,
              (r.status, j.get("error"), leftovers))
        r = c.post("/api/dialogue/tts", {"text": "Hello", "rate": 1000})
        check("K14-H04", "rate 越界（1000）→ 400（不触发合成）", r.status == 400, (r.status, r.json()))
        stop_quiet(proc); servers.remove(proc)

    except Exception as e:
        import traceback
        traceback.print_exc()
        check("HARNESS", "安全收尾测试脚本异常", False, f"{type(e).__name__}: {e}")
    finally:
        for p in servers:
            stop_quiet(p)
        if proc in servers:
            stop_quiet(proc)
        shutil.rmtree(tmp, ignore_errors=True)

    real_after = snapshot_real_data()
    check("DATA-01", "测试全程未改动真实 study.db 与知识库 JSON（SHA256 前后一致）",
          real_before == real_after,
          {k: (real_before[k][:12], real_after[k][:12]) for k in real_before if real_before[k] != real_after[k]})

    passed = sum(1 for c in CASES if c["ok"])
    print("\n" + "=" * 66)
    print(f"V1.1 安全收尾验证：{passed}/{len(CASES)} 通过")
    out = {"time": datetime.now().isoformat(timespec="seconds"),
           "passed": passed, "total": len(CASES), "cases": CASES}
    with open(os.path.join(RESULTS_DIR, "security_hardening_v11.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("结果已写入:", os.path.join(RESULTS_DIR, "security_hardening_v11.json"))
    sys.exit(0 if passed == len(CASES) else 1)


if __name__ == "__main__":
    main()