# -*- coding: utf-8 -*-
"""
V1.1 K-12 真实浏览器（Chrome headless）CSP 验证，独立临时副本，绝不触碰真实数据。

验证内容：
  1. 临时副本上放两个测试页（/about、/method，仅临时副本）：
     - /about：同源外部脚本登录，监听 securitypolicyviolation，确认登录流程在 CSP 下无违规
     - /method：CSP 生效性验证——内联 <script> 与 onclick 内联事件被拦截并产生违规事件，
                同源外部脚本 / 内联 style 属性 / 同源 fetch 仍正常工作
  2. 真实页面（临时副本里的 HTML 仅追加探针脚本）：/、/login?expired=1、/app、/dialogue、/coach
     在登录前后分别加载，确认 securitypolicyviolation 为空（现有英语训练脚本在 CSP 下正常）
  3. 同一 Chrome profile 再起一次进程（模拟浏览器重启）访问 /app 与 /：仍保持登录且无 CSP 违规

用法：python3 tests/browser_check_v11.py
"""
import json
import os
import re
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

PROBE_JS = r"""
(function () {
  window.__cspViolations = [];
  document.addEventListener('securitypolicyviolation', function (e) {
    window.__cspViolations.push((e.violatedDirective || '') + '|' + (e.blockedURI || ''));
  });
})();
"""

REAL_REPORT_JS = r"""
(function () {
  function emit() {
    if (document.getElementById('out')) return;
    var pre = document.createElement('pre');
    pre.id = 'out';
    pre.textContent = 'RESULT_START\n' +
      'csp_violations=' + JSON.stringify(window.__cspViolations || []) + '\n' +
      'scripts=' + JSON.stringify(Array.prototype.map.call(document.scripts, function (s) {
        return s.getAttribute('src') || 'inline';
      })) + '\nRESULT_END';
    document.body.appendChild(pre);
  }
  window.addEventListener('load', function () { setTimeout(emit, 800); });
})();
"""

ABOUT_JS = r"""
const out = [];
const log = (k, v) => out.push(k + '=' + JSON.stringify(v));
async function run() {
  try {
    const lr = await fetch('/api/auth/login', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({username: 'admin', password: PW})
    });
    const lj = await lr.json();
    log('login_status', lr.status);
    log('login_ok', lj.ok);
    log('csp_violations', window.__cspViolations || []);
  } catch (e) { log('exception', String(e)); }
  document.getElementById('out').textContent = 'RESULT_START\n' + out.join('\n') + '\nRESULT_END';
}
run();
"""

ATTACK_JS = r"""
(async function () {
  var out = {};
  var btn = document.getElementById('inline-btn');
  if (btn) btn.click();
  var styled = document.getElementById('styled');
  var color = styled ? getComputedStyle(styled).color : '';
  try {
    var hr = await fetch('/api/health');
    out.connect_ok = hr.status === 200;
  } catch (e) { out.connect_ok = false; }
  await new Promise(function (r) { setTimeout(r, 350); });
  out.external_ran = true;
  out.inline_script_ran = !!window.__inlineRan;
  out.inline_handler_ran = !!window.__inlineHandlerRan;
  out.inline_style_ok = color === 'rgb(255, 0, 0)';
  out.csp_violations = window.__cspViolations || [];
  out.directives = out.csp_violations.map(function (v) { return v.split('|')[0]; });
  document.getElementById('out').textContent = 'RESULT_START\n' +
    Object.keys(out).map(function (k) { return k + '=' + JSON.stringify(out[k]); }).join('\n') +
    '\nRESULT_END';
})();
"""

ABOUT_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>v11 login</title>
<script src="/static/__v11_probe.js"></script></head>
<body><pre id="out">PENDING</pre><script src="/static/__v11_about.js"></script></body></html>
"""

ATTACK_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>v11 csp</title>
<script src="/static/__v11_probe.js"></script></head>
<body><pre id="out">PENDING</pre>
<div id="styled" style="color: rgb(255, 0, 0)">inline style allowed</div>
<script>window.__inlineRan = true;</script>
<button id="inline-btn" onclick="window.__inlineHandlerRan = true">btn</button>
<script src="/static/__v11_attack.js"></script></body></html>
"""


def chrome_dom(url, profile, budget=8000):
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
           "--no-default-browser-check", "--disable-extensions",
           f"--user-data-dir={profile}", f"--virtual-time-budget={budget}",
           "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return p.stdout, p.stderr, p.returncode


def parse_result(dom):
    m = re.search(r'<pre id="out">(.*?)</pre>', dom, re.S)
    if not m:
        return None
    seg = m.group(1)
    if "RESULT_START" not in seg or "RESULT_END" not in seg:
        return None
    seg = seg.split("RESULT_START", 1)[1].split("RESULT_END", 1)[0]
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
        cases.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:800]})
        print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))

    tmp = tempfile.mkdtemp(prefix="ea_v11_browser_")
    proc = None
    try:
        R.copy_tree(tmp)
        sa_dir = os.path.join(tmp, "Sentence_Agent")
        static = os.path.join(sa_dir, "static")

        # 测试页与探针（仅临时副本）
        pw_js = json.dumps(R.TEST_PW).replace("</", "<\\/")
        with open(os.path.join(static, "public_about.html"), "w", encoding="utf-8") as f:
            f.write(ABOUT_HTML)
        with open(os.path.join(static, "public_method.html"), "w", encoding="utf-8") as f:
            f.write(ATTACK_HTML)
        with open(os.path.join(static, "__v11_probe.js"), "w", encoding="utf-8") as f:
            f.write(PROBE_JS)
        with open(os.path.join(static, "__v11_realreport.js"), "w", encoding="utf-8") as f:
            f.write(REAL_REPORT_JS)
        with open(os.path.join(static, "__v11_about.js"), "w", encoding="utf-8") as f:
            f.write(ABOUT_JS.replace("PW", pw_js))
        with open(os.path.join(static, "__v11_attack.js"), "w", encoding="utf-8") as f:
            f.write(ATTACK_JS)

        # 真实页面追加探针（仅临时副本，真实文件不改）
        real_pages = []
        for fn in sorted(os.listdir(static)):
            if not fn.endswith(".html") or fn in ("public_about.html", "public_method.html"):
                continue
            p = os.path.join(static, fn)
            s = open(p, encoding="utf-8").read()
            if "<head>" in s and "</body>" in s:
                s = s.replace("<head>", '<head>\n<script src="/static/__v11_probe.js"></script>', 1)
                s = s.replace("</body>", '<script src="/static/__v11_realreport.js"></script>\n</body>', 1)
                open(p, "w", encoding="utf-8").write(s)
                real_pages.append(fn)
        check("CSP-B00", "临时副本全部真实 HTML 已追加 CSP 探针（真实文件未改）",
              len(real_pages) >= 7, real_pages)

        port = R.free_port()
        pw_hash = R.make_password_hash(sa_dir)
        env = R.server_env(pw_hash)
        env.pop("TRUST_PROXY", None)
        proc = R.start_server(sa_dir, port, env, os.path.join(tmp, "server.log"))
        base = f"http://127.0.0.1:{port}"
        profile = os.path.join(tmp, "chrome_profile")

        # ---- 1. 未登录真实公开页：/ 与 /login?expired=1 ----
        dom, err, rc = chrome_dom(base + "/", profile)
        d = parse_result(dom)
        check("CSP-B01", "未登录首页在 CSP 下加载无违规（public_home.js 正常运行）",
              d is not None and d.get("csp_violations") == []
              and any(str(s).startswith("/static/") for s in d.get("scripts", [])),
              (d.get("csp_violations") if d else None, rc))
        dom, err, rc = chrome_dom(base + "/login?expired=1", profile)
        d = parse_result(dom)
        check("CSP-B02", "登录页在 CSP 下加载无违规，仍显示「登录已过期」提示",
              d is not None and d.get("csp_violations") == [] and "登录已过期" in dom,
              (d.get("csp_violations") if d else None, "登录已过期" in dom))

        # ---- 2. CSP 攻击/生效性验证页 /method ----
        dom, err, rc = chrome_dom(base + "/method", profile, budget=10000)
        d = parse_result(dom)
        print("  CSP 生效性页面结果:", json.dumps(d, ensure_ascii=False) if d else None)
        check("CSP-B03", "CSP 拦截内联 <script>（未执行且产生 script-src 违规事件）",
              d is not None and d.get("inline_script_ran") is False
              and any(str(x).startswith("script-src") for x in d.get("directives", [])), d)
        check("CSP-B04", "CSP 拦截内联 onclick 事件处理器（未执行且有违规事件）",
              d is not None and d.get("inline_handler_ran") is False
              and any("script-src-attr" in str(x) or str(x).startswith("script-src") for x in d.get("directives", []))
              and len(d.get("csp_violations", [])) >= 2, d)
        check("CSP-B05", "CSP 下同源外部脚本、内联 style 属性、同源 fetch 均正常工作",
              d is not None and d.get("external_ran") is True and d.get("inline_style_ok") is True
              and d.get("connect_ok") is True, d)
        check("CSP-B06", "违规全部来自脚本策略，未误伤 style/media/font（无 style-src 等违规）",
              d is not None and all(str(x).startswith("script-src") for x in d.get("directives", [])),
              d.get("directives") if d else None)

        # ---- 3. 登录（外部脚本页面 /about）并确认无 CSP 违规 ----
        dom, err, rc = chrome_dom(base + "/about", profile)
        d = parse_result(dom)
        check("CSP-B07", "同源外部脚本页面登录成功且无 CSP 违规",
              d is not None and d.get("login_status") == 200 and d.get("login_ok") is True
              and d.get("csp_violations") == [], d)

        # ---- 4. 已登录真实私人页：/app、/dialogue、/coach 及首页 ----
        spec = [
            ("CSP-B08", "/app", "造句训练页", lambda dom: ('id="answer"' in dom or 'id="submit-btn"' in dom) and 'id="login-form"' not in dom),
            ("CSP-B09", "/dialogue", "口语陪练页", lambda dom: ('id="scene-grid"' in dom or 'id="start-btn"' in dom) and 'id="login-form"' not in dom),
            ("CSP-B10", "/coach", "学习教练页", lambda dom: ('id="plan-list"' in dom or 'id="export-btn"' in dom) and 'id="login-form"' not in dom),
            ("CSP-B11", "/", "已登录首页（按钮变进入学习区）", lambda dom: "进入学习区" in dom),
        ]
        for cid, path, label, dom_ok in spec:
            dom, err, rc = chrome_dom(base + path, profile, budget=9000)
            d = parse_result(dom)
            v = d.get("csp_violations") if d else None
            check(cid, f"{label}（{path}）在 CSP 下脚本正常且无违规",
                  d is not None and v == [] and dom_ok(dom), (v, dom_ok(dom), f"len={len(dom)}"))

        # ---- 5. 浏览器重启（同一 profile 新进程）：会话保持 + CSP 无违规 ----
        dom, err, rc = chrome_dom(base + "/app", profile, budget=9000)
        d = parse_result(dom)
        check("CSP-B12", "浏览器重启后访问 /app：仍保持登录、页面脚本正常、无 CSP 违规",
              d is not None and d.get("csp_violations") == []
              and ('id="answer"' in dom or 'id="submit-btn"' in dom) and 'id="login-form"' not in dom,
              (d.get("csp_violations") if d else None, f"len={len(dom)}"))
        dom, err, rc = chrome_dom(base + "/coach", profile, budget=9000)
        d = parse_result(dom)
        check("CSP-B13", "浏览器重启后访问 /coach：无 CSP 违规且进入学习教练页",
              d is not None and d.get("csp_violations") == [] and 'id="login-form"' not in dom
              and ('id="plan-list"' in dom or 'id="export-btn"' in dom),
              (d.get("csp_violations") if d else None, f"len={len(dom)}"))
    except Exception as e:
        import traceback
        traceback.print_exc()
        check("HARNESS", "CSP 浏览器检查脚本异常", False, f"{type(e).__name__}: {e}")
    finally:
        if proc:
            R.stop_server(proc)
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for c in cases if c["ok"])
    print("\n" + "=" * 66)
    print(f"CSP 浏览器检查：{passed}/{len(cases)} 通过")
    out = {"time": datetime.now().isoformat(timespec="seconds"),
           "chrome": "Google Chrome 159 (headless=new, --dump-dom)",
           "passed": passed, "total": len(cases), "cases": cases}
    with open(os.path.join(RESULTS_DIR, "browser_check_v11.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("结果已写入:", os.path.join(RESULTS_DIR, "browser_check_v11.json"))
    sys.exit(0 if passed == len(cases) else 1)


if __name__ == "__main__":
    main()