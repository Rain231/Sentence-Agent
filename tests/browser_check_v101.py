# -*- coding: utf-8 -*-
"""
V1.0.1 真实浏览器（Chrome headless）冒烟检查：
验证「真实浏览器引擎」下的 Cookie、sessionStorage、CSRF 与重启后会话行为。

做法（只在 /tmp 临时副本上）：
  - 在临时副本的 static/ 下写入两个**仅测试用**页面，用同源 fetch 走真实浏览器流程
  - 用同一个 Chrome 用户数据目录（profile）启动多次 Chrome 进程：
      第 1 次：登录 → 清空 sessionStorage（模拟新标签页）→ 无 token 提交 403
               → GET /api/auth/csrf → 带 token 提交 200
      第 2 次（=浏览器重启）：带持久 Cookie 访问 / → 按钮变「进入学习区」→ /app 200
      第 3 次：新标签页页面：无 token 403 → 取 token → 提交 200
      第 4 次：/login?expired=1 → 显示「登录已过期」文案
      第 5 次：无 Cookie 访问 /app → 落到登录页
用法：python3 tests/browser_check_v101.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import regression_v101 as R  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
RESULTS_DIR = os.path.join(ROOT, "tests", "results")

PAGE1 = """<!doctype html><html><head><meta charset="utf-8"><title>t1</title></head>
<body><pre id="out">PENDING</pre><script src="/static/__v101_p1.js"></script></body></html>
"""

PAGE2 = """<!doctype html><html><head><meta charset="utf-8"><title>t2</title></head>
<body><pre id="out">PENDING</pre><script src="/static/__v101_p2.js"></script></body></html>
"""

# V1.1 K-12 收紧 CSP 后，页面不允许内联 <script>；测试脚本改为同源外部 JS 文件
PAGE1_JS = """
const cspViolations = [];
document.addEventListener('securitypolicyviolation', e => cspViolations.push(e.violatedDirective + ':' + e.blockedURI));
const out = [];
const log = (k, v) => out.push(k + "=" + JSON.stringify(v));
async function post(url, body, headers) {
  return fetch(url, {method: 'POST', headers: Object.assign({'Content-Type': 'application/json'}, headers || {}), body: JSON.stringify(body)});
}
async function run() {
  try {
    const anon = await fetch('/api/stats');
    log('anon_stats_status', anon.status);
    const bad = await fetch('/api/auth/login', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({username: 'admin', password: 'wrong-pw'})});
    log('bad_login_status', bad.status);
    const lr = await fetch('/api/auth/login', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({username: 'admin', password: PW})});
    const lj = await lr.json();
    log('login_status', lr.status);
    log('login_ok', lj.ok);
    log('cookie_visible_to_js', document.cookie.indexOf('session=') >= 0);
    // 模拟「新开标签页」：sessionStorage 为空，但 Cookie 仍在
    sessionStorage.clear();
    const payload = {mode: 'sentence', question: '她喜欢牛奶。', reference: 'She likes milk.', answer: 'She likes milk.'};
    const p1 = await post('/api/submit', payload, {});
    log('newtab_no_token_status', p1.status);
    log('newtab_no_token_error', (await p1.json()).error || '');
    const cr = await fetch('/api/auth/csrf');
    const cj = await cr.json();
    log('csrf_status', cr.status);
    log('csrf_len', (cj.csrf_token || '').length);
    const p2 = await post('/api/submit', payload, {'X-CSRF-Token': cj.csrf_token});
    const pj = await p2.json();
    log('newtab_token_submit_status', p2.status);
    log('newtab_token_submit_correct', pj.correct);
    // 模拟页面刷新：token 存在 sessionStorage，刷新后重新读取
    sessionStorage.setItem('csrf_token', cj.csrf_token);
    const again = sessionStorage.getItem('csrf_token');
    const p3 = await post('/api/submit', payload, {'X-CSRF-Token': again});
    log('refresh_token_submit_status', p3.status);
    log('csp_violations', cspViolations);
  } catch (e) { log('exception', String(e)); }
  document.getElementById('out').textContent = 'RESULT_START\\n' + out.join('\\n') + '\\nRESULT_END';
}
run();
"""

PAGE2_JS = """
const cspViolations = [];
document.addEventListener('securitypolicyviolation', e => cspViolations.push(e.violatedDirective + ':' + e.blockedURI));
const out = [];
const log = (k, v) => out.push(k + "=" + JSON.stringify(v));
async function run() {
  try {
    log('sessionstorage_token_after_restart', sessionStorage.getItem('csrf_token'));
    const st = await (await fetch('/api/auth/status')).json();
    log('status_after_restart', st.authenticated);
    const payload = {mode: 'sentence', question: '她喜欢牛奶。', reference: 'She likes milk.', answer: 'She likes milk.'};
    const p1 = await fetch('/api/submit', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
    log('restart_no_token_status', p1.status);
    const cj = await (await fetch('/api/auth/csrf')).json();
    log('restart_csrf_len', (cj.csrf_token || '').length);
    const p2 = await fetch('/api/submit', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': cj.csrf_token}, body: JSON.stringify(payload)});
    const pj = await p2.json();
    log('restart_token_submit_status', p2.status);
    log('restart_token_submit_correct', pj.correct);
    log('csp_violations', cspViolations);
  } catch (e) { log('exception', String(e)); }
  document.getElementById('out').textContent = 'RESULT_START\\n' + out.join('\\n') + '\\nRESULT_END';
}
run();
"""


def chrome_dom(url, profile, budget=8000):
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
           "--no-default-browser-check", "--disable-extensions",
           f"--user-data-dir={profile}", f"--virtual-time-budget={budget}",
           "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return p.stdout, p.stderr, p.returncode


def parse_result(dom):
    import re
    m = re.search(r'<pre id="out">(.*?)</pre>', dom, re.S)
    if not m:
        return None
    seg = m.group(1)
    if "RESULT_START" not in seg or "RESULT_END" not in seg:
        return None
    seg = seg.split("RESULT_START", 1)[1].split("RESULT_END", 1)[0]
    # dump-dom 会把文本节点里的 & < > 转义
    seg = (seg.replace("&quot;", '"').replace("&#39;", "'")
              .replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&"))
    data = {}
    for line in seg.strip().splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            try:
                data[k.strip()] = json.loads(v.strip())
            except Exception:
                data[k.strip()] = v.strip()
    return data


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    cases = []

    def check(cid, name, ok, detail=""):
        cases.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))

    tmp = tempfile.mkdtemp(prefix="ea_v101_browser_")
    proc = None
    try:
        R.copy_tree(tmp)
        sa_dir = os.path.join(tmp, "Sentence_Agent")
        static = os.path.join(sa_dir, "static")
        pw_js = json.dumps(R.TEST_PW).replace("</", "<\\/")
        # 静态目录的 .html 按 text/plain 返回，浏览器不会执行；
        # 所以只在临时副本里借用公开页面路由 /about、/method 的文件来放测试页
        with open(os.path.join(static, "public_about.html"), "w", encoding="utf-8") as f:
            f.write(PAGE1)
        with open(os.path.join(static, "public_method.html"), "w", encoding="utf-8") as f:
            f.write(PAGE2)
        with open(os.path.join(static, "__v101_p1.js"), "w", encoding="utf-8") as f:
            f.write(PAGE1_JS.replace("PW", pw_js))
        with open(os.path.join(static, "__v101_p2.js"), "w", encoding="utf-8") as f:
            f.write(PAGE2_JS)

        port = R.free_port()
        pw_hash = R.make_password_hash(sa_dir)
        env = R.server_env(pw_hash)
        log_path = os.path.join(tmp, "server.log")
        proc = R.start_server(sa_dir, port, env, log_path)
        profile = os.path.join(tmp, "chrome_profile")
        base = f"http://127.0.0.1:{port}"

        # ---- 第 1 次启动 Chrome：登录 + 新标签页 + 刷新模拟 ----
        dom, err, rc = chrome_dom(base + "/about", profile)
        d = parse_result(dom)
        check("B-00", "Chrome headless 运行测试页并回传结果", d is not None,
              f"rc={rc} err={err[-200:] if err else ''} dom_len={len(dom)}")
        if d is None:
            raise RuntimeError("测试页无结果，无法继续")
        print("  第1次结果:", json.dumps(d, ensure_ascii=False))
        check("B-01", "匿名调 /api/stats → 401", d.get("anon_stats_status") == 401, d)
        check("B-02", "错误密码登录 → 401", d.get("bad_login_status") == 401, d)
        check("B-03", "真实浏览器登录 → 200 且 HttpOnly Cookie 对 JS 不可见",
              d.get("login_status") == 200 and d.get("login_ok") is True
              and d.get("cookie_visible_to_js") is False, d)
        check("K01-B01", "新标签页（无 token）提交 → 403 并返回中文 CSRF 错误提示",
              d.get("newtab_no_token_status") == 403
              and "CSRF" in str(d.get("newtab_no_token_error", "")), d)
        check("K01-B02", "新标签页 GET /api/auth/csrf → 200 取回 token",
              d.get("csrf_status") == 200 and (d.get("csrf_len") or 0) >= 16, d)
        check("K01-B03", "新标签页带 X-CSRF-Token 提交 → 200 判对",
              d.get("newtab_token_submit_status") == 200
              and d.get("newtab_token_submit_correct") is True, d)
        check("K01-B04", "刷新页面（从 sessionStorage 读回 token）再次提交 → 200",
              d.get("refresh_token_submit_status") == 200, d)
        check("K12-B01", "外部脚本页面在 CSP 下运行无违规（securitypolicyviolation 为空）",
              d.get("csp_violations") == [], d.get("csp_violations"))

        # ---- 第 2 次启动 Chrome（同 profile = 浏览器重启）：首页按钮 ----
        dom, err, rc = chrome_dom(base + "/", profile, budget=6000)
        ok_home = ("进入学习区" in dom and "/app" in dom)
        check("K01-B05", "浏览器重启后（同 profile）访问首页 → 按钮已变为「进入学习区」→ /app",
              ok_home, f"len={len(dom)} has进入学习区={'进入学习区' in dom}")
        dom, err, rc = chrome_dom(base + "/app", profile, budget=6000)
        check("K01-B06", "浏览器重启后访问 /app → 直接进入造句训练页（未被踢回登录页）",
              ('id="answer"' in dom or 'id="submit-btn"' in dom)
              and 'id="login-form"' not in dom, f"len={len(dom)}")
        dom, err, rc = chrome_dom(base + "/dialogue", profile, budget=6000)
        check("K01-B07", "浏览器重启后访问 /dialogue → 进入口语陪练页",
              ('id="scene-grid"' in dom or 'id="start-btn"' in dom)
              and 'id="login-form"' not in dom, f"len={len(dom)}")
        dom, err, rc = chrome_dom(base + "/coach", profile, budget=6000)
        check("K01-B08", "浏览器重启后访问 /coach → 进入学习教练页",
              ('id="plan-list"' in dom or 'id="export-btn"' in dom)
              and 'id="login-form"' not in dom, f"len={len(dom)}")

        # ---- 第 3 次启动 Chrome：重启后新标签页（sessionStorage 为空）----
        dom, err, rc = chrome_dom(base + "/method", profile)
        d2 = parse_result(dom)
        print("  第3次结果:", json.dumps(d2, ensure_ascii=False) if d2 else None)
        check("K01-B09", "重启后新标签页 sessionStorage 无 token，但仍为已登录状态",
              d2 is not None and d2.get("sessionstorage_token_after_restart") in (None, "null")
              and d2.get("status_after_restart") is True, d2)
        check("K01-B10", "重启后新标签页无 token 提交 → 403（不静默失败）",
              d2 is not None and d2.get("restart_no_token_status") == 403, d2)
        check("K01-B11", "重启后新标签页取 token → 带 token 提交 → 200 判对",
              d2 is not None and (d2.get("restart_csrf_len") or 0) >= 16
              and d2.get("restart_token_submit_status") == 200
              and d2.get("restart_token_submit_correct") is True, d2)
        check("K12-B02", "重启后新标签页页面在 CSP 下无违规",
              d2 is not None and d2.get("csp_violations") == [], d2.get("csp_violations") if d2 else None)

        # ---- 第 4/5 次：全新 profile（未登录）----
        profile2 = os.path.join(tmp, "chrome_profile_anon")
        dom, err, rc = chrome_dom(base + "/login?expired=1", profile2, budget=6000)
        check("P1-B01", "登录页 ?expired=1 显示「登录已过期」明确提示",
              "登录已过期" in dom, f"len={len(dom)}")
        dom, err, rc = chrome_dom(base + "/app", profile2, budget=6000)
        check("K04-B01", "全新浏览器（无 Cookie）访问 /app → 自动落到登录页",
              'id="login-form"' in dom and 'id="answer"' not in dom, f"len={len(dom)}")
        dom, err, rc = chrome_dom(base + "/", profile2, budget=6000)
        check("K03-B01", "未登录访问首页 → 显示登录入口（不是「进入学习区」）",
              "进入学习区" not in dom and ("登录" in dom or "login" in dom.lower()),
              f"len={len(dom)}")

        # 退出登录（真实浏览器）用第 1 个 profile 再起一次：首页有退出链接但属 app 页面内
        # 此处仅确认 /login?next=%2Fapp 登录页能正确读取 next 参数（DOM 不含 next 文本，检查脚本已覆盖）
    except Exception as e:
        import traceback
        traceback.print_exc()
        check("HARNESS", "浏览器检查脚本异常", False, f"{type(e).__name__}: {e}")
    finally:
        if proc:
            R.stop_server(proc)
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for c in cases if c["ok"])
    print("\n" + "=" * 66)
    print(f"浏览器检查：{passed}/{len(cases)} 通过")
    out = {"time": datetime.now().isoformat(timespec="seconds"),
           "chrome": "Google Chrome 159 (headless=new, --dump-dom)",
           "passed": passed, "total": len(cases), "cases": cases}
    with open(os.path.join(RESULTS_DIR, "browser_check_v101.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("结果已写入:", os.path.join(RESULTS_DIR, "browser_check_v101.json"))
    sys.exit(0 if passed == len(cases) else 1)


if __name__ == "__main__":
    main()