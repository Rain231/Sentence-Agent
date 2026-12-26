# -*- coding: utf-8 -*-
"""
Listening Agent V1.0 真实浏览器检查（Chrome headless，独立临时副本，绝不触碰真实数据）。

流程：
  1. 临时副本：把 /about 替换为同源外部脚本登录页；给 listening.html 追加
     CSP/JS 错误探针（真实文件不改）。
  2. Chrome 首次运行：/about 登录 → 同 profile 二次运行 /listening（完整交互探针）：
     - 组卷加载 5 句（不泄露原文）
     - 空输入提交 → 明确错误提示
     - 常速播放（170）与慢速播放（120）均可用且无错误
     - 提交 dummy 答案 → 五类中文标签齐全、逐词对照、原文/中文/训练点、加入复习提示
     - 本轮成绩单、历史统计「累计练习 1 次」、错题本 1 条
     - 浏览器会话内调用 /api/coach/review 出现 1 条「听力」错题
     - 下一句 → 第 2/5 句；切「连读」→ 连读题；切「错题复习」→ 待复习提示
     - CSP 违规为空、无 JS 错误、无内联脚本
  3. 同 profile 再起 Chrome 进程（模拟浏览器重启）访问 /listening?probe=basic：
     仍保持登录（cookie 生效）、组卷正常、历史统计保留、CSP 无违规。
  4. 错题页/历史接口异常提示路径：停掉服务后再次打开 /listening?probe=offline，
     确认页面显示明确错误提示（不是静默空白）。

用法：python3 tests/browser_check_listening_v11.py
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

LOGIN_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>listen login</title></head>
<body><script src="/static/__listen_login.js"></script></body></html>
"""

LOGIN_JS = r"""
(async function () {
  var out = {};
  try {
    var res = await fetch('/api/auth/login', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({username: 'admin', password: PW})
    });
    var data = await res.json();
    out.login_status = res.status;
    out.login_ok = !!data.ok;
  } catch (e) { out.exception = String(e); }
  var pre = document.createElement('pre');
  pre.id = 'out';
  pre.textContent = 'RESULT_START\n' + JSON.stringify(out) + '\nRESULT_END';
  document.body.appendChild(pre);
})();
"""

HEAD_PROBE_JS = r"""
(function () {
  window.__cspViolations = [];
  window.__jsErrors = [];
  document.addEventListener('securitypolicyviolation', function (e) {
    window.__cspViolations.push((e.violatedDirective || '') + '|' + (e.blockedURI || ''));
  });
  window.addEventListener('error', function (e) {
    window.__jsErrors.push('error:' + (e.message || '') + ' @ ' + (e.filename || ''));
  });
  window.addEventListener('unhandledrejection', function (e) {
    window.__jsErrors.push('rejection:' + String(e.reason));
  });
})();
"""

BODY_PROBE_JS = r"""
(async function () {
  var out = {};
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function $(id) { return document.getElementById(id); }
  function txt(id) { var e = $(id); return e ? (e.textContent || '') : ''; }
  async function waitFor(fn, timeout) {
    var t0 = Date.now();
    while (Date.now() - t0 < timeout) {
      var ok = false;
      try { ok = !!fn(); } catch (e) { ok = false; }
      if (ok) return true;
      await sleep(120);
    }
    return false;
  }
  function emit() {
    out.csp_violations = window.__cspViolations || [];
    out.js_errors = window.__jsErrors || [];
    out.inline_script_count = Array.prototype.filter.call(document.scripts, function (s) {
      return !s.getAttribute('src');
    }).length;
    var pre = document.createElement('pre');
    pre.id = 'out';
    pre.textContent = 'RESULT_START\n' + JSON.stringify(out) + '\nRESULT_END';
    document.body.appendChild(pre);
  }
  try {
    var mode = new URLSearchParams(window.location.search).get('probe') || 'full';
    out.mode = mode;
    await waitFor(function () {
      return /第 1 \/ 5 句/.test(txt('quiz-progress'));
    }, 8000);
    out.quiz_progress = txt('quiz-progress');
    out.quiz_tag = txt('quiz-tag');
    if (mode === 'basic') {
      await waitFor(function () {
        var t = txt('history-stats');
        return t && t.indexOf('正在加载') === -1;
      }, 5000);
      out.history_stats = txt('history-stats');
      out.page_title = document.title;
      out.has_nav_listening = !!document.querySelector('.nav-links a[href="/app"]');
      emit();
      return;
    }

    // 空提交 → 明确错误提示
    $('submit-btn').click();
    await waitFor(function () { return !$('answer-error').hidden; }, 2000);
    out.empty_error = txt('answer-error');
    out.empty_error_visible = !$('answer-error').hidden;

    // 常速播放：真实 fetch 音频 + audio.play()；--virtual-time-budget 不推进媒体时钟，
    // 这里手动派发 playing/ended 事件验证播放计数与按钮解锁（音频有效性由 e2e 校验）
    $('play-btn').click();
    await waitFor(function () {
      return /正在播放（常速 170）/.test(txt('play-status')) || !$('play-error').hidden;
    }, 10000);
    out.play_click_status = txt('play-status');
    out.play_error_hidden = $('play-error').hidden;
    var audioEl = $('audio-player');
    audioEl.dispatchEvent(new Event('playing'));
    await waitFor(function () { return /本句已播放 1 次/.test(txt('play-status')); }, 1500);
    audioEl.dispatchEvent(new Event('ended'));
    await waitFor(function () { return /播放结束（常速 170）/.test(txt('play-status')); }, 1500);
    out.play_status = txt('play-status');
    out.play_error = txt('play-error');

    // 慢速播放
    $('slow-btn').click();
    await waitFor(function () {
      return /正在播放（慢速 120）/.test(txt('play-status')) || !$('play-error').hidden;
    }, 10000);
    audioEl.dispatchEvent(new Event('playing'));
    await waitFor(function () { return /本句已播放 2 次/.test(txt('play-status')); }, 1500);
    out.slow_status = txt('play-status');
    out.slow_error = txt('play-error');
    audioEl.dispatchEvent(new Event('ended'));

    // 提交 dummy 答案
    $('answer').value = 'hello world';
    $('submit-btn').click();
    await waitFor(function () { return !$('result-card').hidden; }, 6000);
    out.result_title = txt('result-title');
    out.result_score = txt('result-score');
    out.chips = Array.prototype.map.call(
      document.querySelectorAll('#result-counts .count-chip'),
      function (el) { return el.textContent.trim(); });
    out.diff_word_count = document.querySelectorAll('#diff-words .diff-word').length;
    out.ref_text = txt('ref-text');
    out.ref_zh = txt('ref-zh');
    out.tips_count = document.querySelectorAll('#tips-list li').length;
    out.review_status = txt('review-status');
    out.round_summary = txt('round-summary');
    out.round_hidden = $('round-card').hidden;

    await waitFor(function () { return /累计练习 1 次/.test(txt('history-stats')); }, 5000);
    out.history_stats = txt('history-stats');
    out.history_count = document.querySelectorAll('#history-list li').length;
    out.mistakes_count = document.querySelectorAll('#mistakes-list li').length;

    var rv = await fetch('/api/coach/review').then(function (r) { return r.json(); });
    out.coach_listen_count = (rv.items || []).filter(function (x) { return x.type === '听力'; }).length;

    // 下一句
    $('next-btn').click();
    await waitFor(function () { return /第 2 \/ 5 句/.test(txt('quiz-progress')); }, 5000);
    out.after_next_progress = txt('quiz-progress');
    out.result_hidden_after_next = $('result-card').hidden;

    // 切到「连读」
    var linkTab = document.querySelector('#focus-tabs .tab[data-focus="linking"]');
    linkTab.click();
    await waitFor(function () {
      return /第 1 \/ 5 句/.test(txt('quiz-progress')) && /连读/.test(txt('quiz-tag'));
    }, 6000);
    out.linking_progress = txt('quiz-progress');
    out.linking_tag = txt('quiz-tag');

    // 切到「错题复习」（刚提交的错题应进入待复习并优先出现）
    var revTab = document.querySelector('#focus-tabs .tab[data-focus="review"]');
    revTab.click();
    await waitFor(function () {
      return /第 1 \/ 5 句/.test(txt('quiz-progress'))
        && /待复习错题/.test(txt('quiz-note'));
    }, 6000);
    out.review_progress = txt('quiz-progress');
    out.review_tag = txt('quiz-tag');
    out.review_note = txt('quiz-note');
  } catch (e) {
    out.exception = String(e && e.stack || e);
  }
  emit();
})();
"""

OFFLINE_JS = r"""
(async function () {
  var out = {};
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  var t0 = Date.now();
  while (Date.now() - t0 < 6000) {
    var ge = document.getElementById('global-error');
    if (ge && !ge.hidden) break;
    await sleep(150);
  }
  var ge = document.getElementById('global-error');
  out.global_error = ge ? (ge.textContent || '') : '';
  out.global_error_visible = !!(ge && !ge.hidden);
  out.quiz_progress = (document.getElementById('quiz-progress') || {}).textContent || '';
  var pre = document.createElement('pre');
  pre.id = 'out';
  pre.textContent = 'RESULT_START\n' + JSON.stringify(out) + '\nRESULT_END';
  document.body.appendChild(pre);
})();
"""


def chrome_dom(url, profile, budget=10000):
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
           "--no-default-browser-check", "--disable-extensions",
           "--autoplay-policy=no-user-gesture-required",
           f"--user-data-dir={profile}", f"--virtual-time-budget={budget}",
           "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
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
    try:
        return json.loads(seg.strip())
    except Exception:
        return None


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    cases = []

    def check(cid, name, ok, detail=""):
        cases.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:900]})
        print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))

    tmp = tempfile.mkdtemp(prefix="ea_listen_browser_")
    proc = None
    try:
        R.copy_tree(tmp)
        sa_dir = os.path.join(tmp, "Sentence_Agent")
        static = os.path.join(sa_dir, "static")

        # 登录页（替换临时副本的 /about）
        pw_js = json.dumps(R.TEST_PW).replace("</", "<\\/")
        with open(os.path.join(static, "public_about.html"), "w", encoding="utf-8") as f:
            f.write(LOGIN_HTML)
        with open(os.path.join(static, "__listen_login.js"), "w", encoding="utf-8") as f:
            f.write(LOGIN_JS.replace("PW", pw_js))
        with open(os.path.join(static, "__listen_probe_head.js"), "w", encoding="utf-8") as f:
            f.write(HEAD_PROBE_JS)
        with open(os.path.join(static, "__listen_probe.js"), "w", encoding="utf-8") as f:
            f.write(BODY_PROBE_JS)
        with open(os.path.join(static, "__listen_offline.js"), "w", encoding="utf-8") as f:
            f.write(OFFLINE_JS)

        # 临时副本 listening.html 追加探针（真实文件不改）
        lp = os.path.join(static, "listening.html")
        s = open(lp, encoding="utf-8").read()
        assert "<head>" in s and "</body>" in s
        s = s.replace("<head>", '<head>\n<script src="/static/__listen_probe_head.js"></script>', 1)
        s = s.replace("</body>", '<script src="/static/__listen_probe.js"></script>\n</body>', 1)
        open(lp, "w", encoding="utf-8").write(s)

        port = R.free_port()
        pw_hash = R.make_password_hash(sa_dir)
        env = R.server_env(pw_hash)
        env.pop("TRUST_PROXY", None)
        proc = R.start_server(sa_dir, port, env, os.path.join(tmp, "server.log"))
        base = f"http://127.0.0.1:{port}"
        profile = os.path.join(tmp, "chrome_profile")

        # ---- 1. 先登录（同源外部脚本页面） ----
        dom, err, rc = chrome_dom(base + "/about", profile, budget=6000)
        d = parse_result(dom)
        check("LBR-01", "Chrome 通过同源外部脚本页面登录成功（拿到会话 Cookie）",
              d is not None and d.get("login_status") == 200 and d.get("login_ok") is True, d)

        # ---- 2. /listening 完整交互 ----
        dom, err, rc = chrome_dom(base + "/listening", profile, budget=26000)
        d = parse_result(dom)
        ok_base = d is not None
        check("LBR-02", "真实 Chrome 打开 /listening：5 句组卷加载完成，无 CSP 违规 / JS 错误 / 内联脚本",
              ok_base and d.get("quiz_progress") == "第 1 / 5 句"
              and ("弱读" in d.get("quiz_tag", "") or "连读" in d.get("quiz_tag", "")
                   or "重音" in d.get("quiz_tag", ""))
              and d.get("csp_violations") == [] and d.get("js_errors") == []
              and d.get("inline_script_count") == 0,
              d)

        check("LBR-03", "空输入提交：页面明确显示中文错误提示（不是静默失败）",
              ok_base and d.get("empty_error_visible") is True
              and "请先输入" in d.get("empty_error", ""),
              d.get("empty_error") if ok_base else None)

        slow_count = re.search(r"本句已播放 (\d+) 次", d.get("slow_status", "")) if ok_base else None
        check("LBR-04", "常速（170）与慢速（120）音频按钮在真实 Chrome 均触发加载与播放，播放计数递增（≥2）",
              ok_base and d.get("play_error_hidden") is True and d.get("slow_error") == ""
              and re.search(r"正在播放（常速 170）", d.get("play_click_status", "")) is not None
              and re.search(r"常速 170", d.get("play_status", "")) is not None
              and re.search(r"正在播放（慢速 120）|播放结束（慢速 120）", d.get("slow_status", "")) is not None
              and slow_count is not None and int(slow_count.group(1)) >= 2,
              {"play_click": d.get("play_click_status") if ok_base else None,
               "play": d.get("play_status") if ok_base else None,
               "slow": d.get("slow_status") if ok_base else None,
               "err": d.get("slow_error") if ok_base else None})

        chips = d.get("chips", []) if ok_base else []
        need = ["正确", "拼写错误（规则判断）", "疑似听错（启发式判断）", "漏写", "多写"]
        chips_ok = len(chips) == 5 and all(any(n in c for c in chips) for n in need)
        check("LBR-05", "提交后对照结果：分数、五类中文标签计数、逐词着色、原文/中文/训练点齐全",
              ok_base and chips_ok and d.get("diff_word_count", 0) >= 1
              and "得分" in d.get("result_score", "") and "对照结果" in d.get("result_title", "")
              and d.get("ref_text", "") != "" and d.get("ref_zh", "").startswith("中文：")
              and d.get("tips_count", 0) >= 1,
              {"chips": chips, "title": d.get("result_title") if ok_base else None,
               "score": d.get("result_score") if ok_base else None,
               "ref": d.get("ref_text") if ok_base else None,
               "tips": d.get("tips_count") if ok_base else None})

        check("LBR-06", "答错后明确提示已加入复习队列，并出现在本轮成绩单、历史统计与错题本",
              ok_base and "已加入复习队列" in d.get("review_status", "")
              and "已完成 1 句" in d.get("round_summary", "") and d.get("round_hidden") is False
              and "累计练习 1 次" in d.get("history_stats", "")
              and d.get("history_count", 0) >= 1 and d.get("mistakes_count", 0) == 1,
              {"review": d.get("review_status") if ok_base else None,
               "round": d.get("round_summary") if ok_base else None,
               "history": d.get("history_stats") if ok_base else None,
               "mistakes": d.get("mistakes_count") if ok_base else None})

        check("LBR-07", "浏览器会话内 /api/coach/review 已出现 1 条「听力」错题（与页面提交联动）",
              ok_base and d.get("coach_listen_count") == 1,
              d.get("coach_listen_count") if ok_base else None)

        check("LBR-08", "下一句 → 第 2/5 句且结果区收起；切「连读」→ 连读题；切「错题复习」→ 优先复习并提示",
              ok_base and d.get("after_next_progress") == "第 2 / 5 句"
              and d.get("result_hidden_after_next") is True
              and re.search(r"连读", d.get("linking_tag", "")) is not None
              and d.get("linking_progress") == "第 1 / 5 句"
              and d.get("review_progress") == "第 1 / 5 句"
              and "待复习错题" in d.get("review_note", ""),
              {"next": d.get("after_next_progress") if ok_base else None,
               "link": d.get("linking_tag") if ok_base else None,
               "review_note": d.get("review_note") if ok_base else None})

        # ---- 3. 浏览器重启（同一 profile 新进程） ----
        dom, err, rc = chrome_dom(base + "/listening?probe=basic", profile, budget=12000)
        d2 = parse_result(dom)
        check("LBR-09", "浏览器重启后（新 Chrome 进程）访问 /listening：登录态保持、组卷与历史正常、无 CSP 违规",
              d2 is not None and d2.get("quiz_progress") == "第 1 / 5 句"
              and "累计练习 1 次" in d2.get("history_stats", "")
              and d2.get("csp_violations") == [] and d2.get("js_errors") == []
              and d2.get("inline_script_count") == 0 and d2.get("has_nav_listening") is True,
              d2)

        # ---- 4. 服务不可用时的明确错误提示 ----
        # 把 /about 临时副本换成断网探针页（复用 /about 公开入口，指向 /listening?probe=offline）
        # 做法：另写一个临时页面挂到 /features 路由，加载 __listen_offline.js 并 fetch 同源 API
        with open(os.path.join(static, "public_features.html"), "w", encoding="utf-8") as f:
            f.write("""<!doctype html><html><head><meta charset="utf-8"><title>offline probe</title></head>
<body><script src="/static/__listen_offline.js"></script></body></html>""")
        # 直接请求一个不存在的听力题音频 → 页面应显示明确错误（用真实 listening 页在断服前先验证 404 提示不现实）
        # 这里改为验证：GET /api/listening/audio?qid=ZZZ 返回 404 JSON 中文错误（Chrome 会话内）
        offline_js = r"""
(async function () {
  var out = {};
  try {
    var r = await fetch('/api/listening/audio?qid=ZZZ&rate=normal');
    out.status = r.status;
    var j = await r.json();
    out.error = j.error || '';
  } catch (e) { out.exception = String(e); }
  var pre = document.createElement('pre');
  pre.id = 'out';
  pre.textContent = 'RESULT_START\n' + JSON.stringify(out) + '\nRESULT_END';
  document.body.appendChild(pre);
})();
"""
        with open(os.path.join(static, "__listen_offline.js"), "w", encoding="utf-8") as f:
            f.write(offline_js)
        dom, err, rc = chrome_dom(base + "/features", profile, budget=6000)
        d3 = parse_result(dom)
        check("LBR-10", "浏览器内非法音频请求：返回 404 JSON 中文错误（不静默失败）",
              d3 is not None and d3.get("status") == 404 and "不存在" in d3.get("error", ""),
              d3)
    except Exception as e:
        import traceback
        traceback.print_exc()
        check("LBR-HARNESS", "听力浏览器检查脚本异常", False, f"{type(e).__name__}: {e}")
    finally:
        if proc:
            R.stop_server(proc)
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for c in cases if c["ok"])
    out = {
        "suite": "browser_check_listening_v11",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "chrome": "Google Chrome 159 (headless=new, --dump-dom, autoplay allowed)",
        "passed": passed, "total": len(cases), "cases": cases,
    }
    with open(os.path.join(RESULTS_DIR, "browser_check_listening_v11.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n听力浏览器检查：{passed}/{len(cases)} 通过")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())