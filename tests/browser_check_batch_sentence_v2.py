# -*- coding: utf-8 -*-
"""
真实 Chrome 验证今日训练 5 题批量页：
  - 一次生成 5 道不重复题目
  - 每行独立输入并更新 0/5 → 5/5 进度
  - 点击“提交 5 道题”后每行显示批改结果

只在临时副本运行，不改真实 study.db。
用法：python3 tests/browser_check_batch_sentence_v2.py
"""

import html
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import regression_v101 as R  # noqa: E402
from browser_check_v101 import chrome_dom  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")

LOGIN_PAGE = """<!doctype html><html><head><meta charset="utf-8"></head>
<body><pre id="login-result">PENDING</pre>
<script src="/static/__batch_login.js"></script></body></html>"""

LOGIN_JS = """
async function run() {
  try {
    const response = await fetch('/api/auth/login', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({username: 'admin', password: PW}),
    });
    const data = await response.json();
    sessionStorage.setItem('csrf_token', data.csrf_token || '');
    document.getElementById('login-result').textContent =
      JSON.stringify({status: response.status, ok: data.ok});
  } catch (err) {
    document.getElementById('login-result').textContent =
      JSON.stringify({error: String(err)});
  }
}
run();
"""

BATCH_HOOK = """
(function () {
  async function waitFor(check, timeout) {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      const value = check();
      if (value) return value;
      await new Promise(resolve => setTimeout(resolve, 80));
    }
    return null;
  }
  window.addEventListener('load', async function () {
    try {
      await waitFor(() => document.querySelectorAll('.batch-row').length === 5, 15000);
      const rows = Array.from(document.querySelectorAll('.batch-row'));
      const questions = rows.map(row => {
        const item = row.querySelector('.batch-question');
        return item ? item.textContent.trim() : '';
      });
      const inputs = Array.from(document.querySelectorAll('[data-batch-answer]'));
      const layout = rows[0] ? getComputedStyle(rows[0]).display : '';
      inputs.forEach(input => {
        input.value = 'I want water.';
        input.dispatchEvent(new Event('input', {bubbles: true}));
      });
      const progressAfterInput = document.getElementById('batch-done').textContent.trim();
      document.getElementById('batch-submit').click();
      await waitFor(
        () => document.querySelectorAll('.batch-result-status').length === 5,
        15000
      );
      const submitButton = document.getElementById('batch-submit');
      const result = {
        row_count: rows.length,
        input_count: inputs.length,
        unique_questions: new Set(questions).size,
        progress_after_input: progressAfterInput,
        feedback_count: document.querySelectorAll('.batch-result-status').length,
        submit_disabled: submitButton.disabled,
        submit_text: submitButton.textContent.replace(/\\s+/g, ' ').trim(),
        layout: layout,
        count_badge: document.querySelector('.batch-count-badge').textContent.trim(),
      };
      const pre = document.createElement('pre');
      pre.id = 'batch-test-result';
      pre.textContent = JSON.stringify(result);
      document.body.appendChild(pre);
    } catch (err) {
      const pre = document.createElement('pre');
      pre.id = 'batch-test-result';
      pre.textContent = JSON.stringify({error: String(err)});
      document.body.appendChild(pre);
    }
  });
})();
"""


def parse_pre(dom, element_id):
    match = re.search(
        r'<pre id="' + re.escape(element_id) + r'">(.*?)</pre>', dom, re.S
    )
    if not match:
        return None
    try:
        return json.loads(html.unescape(match.group(1)))
    except Exception:
        return None


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    cases = []

    def check(cid, name, ok, detail=""):
        cases.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:700]})
        print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))

    temp_dir = tempfile.mkdtemp(prefix="ea_batch_browser_")
    server = None
    try:
        R.copy_tree(temp_dir)
        sentence_dir = os.path.join(temp_dir, "Sentence_Agent")
        static_dir = os.path.join(sentence_dir, "static")
        with open(os.path.join(static_dir, "public_about.html"), "w", encoding="utf-8") as file:
            file.write(LOGIN_PAGE)
        password_js = json.dumps(R.TEST_PW).replace("</", "<\\/")
        with open(os.path.join(static_dir, "__batch_login.js"), "w", encoding="utf-8") as file:
            file.write(LOGIN_JS.replace("PW", password_js))
        with open(os.path.join(static_dir, "app.js"), "a", encoding="utf-8") as file:
            file.write("\n" + BATCH_HOOK)

        port = R.free_port()
        password_hash = R.make_password_hash(sentence_dir)
        server = R.start_server(
            sentence_dir, port, R.server_env(password_hash),
            os.path.join(temp_dir, "server.log"),
        )
        profile = os.path.join(temp_dir, "chrome_profile")
        base = f"http://127.0.0.1:{port}"
        login_dom, _, _ = chrome_dom(base + "/about", profile, budget=8000)
        login_result = parse_pre(login_dom, "login-result")
        check(
            "BATCH-B01",
            "真实浏览器登录成功",
            login_result is not None and login_result.get("status") == 200
            and login_result.get("ok") is True,
            login_result,
        )

        app_dom, _, _ = chrome_dom(base + "/app", profile, budget=25000)
        result = parse_pre(app_dom, "batch-test-result")
        check(
            "BATCH-B02",
            "今日训练一次展示 5 道不重复题目和 5 个独立输入框",
            result is not None and result.get("row_count") == 5
            and result.get("input_count") == 5
            and result.get("unique_questions") == 5
            and result.get("count_badge") == "5 道题",
            result,
        )
        check(
            "BATCH-B03",
            "输入 5 题后进度变为 5/5，布局为行式网格",
            result is not None and result.get("progress_after_input") == "5"
            and result.get("layout") == "grid",
            result,
        )
        check(
            "BATCH-B04",
            "统一提交后 5 行均显示批改结果，按钮进入已提交状态",
            result is not None and result.get("feedback_count") == 5
            and result.get("submit_disabled") is True
            and "已提交 5 道题" in str(result.get("submit_text", "")),
            result,
        )
    except Exception as exc:
        import traceback
        traceback.print_exc()
        check("BATCH-B-EXC", "浏览器测试执行异常", False, repr(exc))
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except Exception:
                server.kill()
        shutil.rmtree(temp_dir, ignore_errors=True)

    passed = sum(1 for case in cases if case["ok"])
    total = len(cases)
    output = {
        "suite": "browser_check_batch_sentence_v2",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "total": total,
        "cases": cases,
    }
    with open(os.path.join(RESULTS_DIR, "browser_check_batch_sentence_v2.json"), "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)
    print(f"\n今日训练 5 题批量页真实浏览器测试：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
