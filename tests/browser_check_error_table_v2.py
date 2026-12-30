# -*- coding: utf-8 -*-
"""
真实 Chrome 验证错题表格：
  - 制造重复错题后，错题页只显示去重后的两行
  - 表头包含错误句型/正确句型/意思
  - 点击“不用学”后该行消失

只在临时副本运行，不改真实 study.db。
用法：python3 tests/browser_check_error_table_v2.py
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
from browser_check_v101 import CHROME, chrome_dom  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")

SETUP_PAGE = """<!doctype html><html><head><meta charset="utf-8"></head>
<body><pre id="setup-result">PENDING</pre>
<script src="/static/__error_table_setup.js"></script></body></html>"""

SETUP_JS = """
async function post(path, body, token) {
  return fetch(path, {
    method: 'POST',
    headers: Object.assign({'Content-Type': 'application/json'},
      token ? {'X-CSRF-Token': token} : {}),
    body: JSON.stringify(body),
  });
}
async function run() {
  try {
    const lr = await post('/api/auth/login', {username: 'admin', password: PW});
    const login = await lr.json();
    const token = login.csrf_token;
    sessionStorage.setItem('csrf_token', token);
    const rows = [
      ['她喜欢茶。', 'She likes tea.', 'She like tea.'],
      ['她喜欢茶。', 'She likes tea.', 'She likes teas.'],
      ['她喜欢茶。', 'She likes tea.', 'She like teas.'],
      ['她喜欢咖啡。', 'She likes coffee.', 'She like coffee.'],
    ];
    for (const row of rows) {
      await post('/api/submit', {
        mode: 'sentence', question: row[0], reference: row[1],
        answer: row[2], independent: true, item_key: 'UI-' + row[1],
      }, token);
    }
    const errors = await (await fetch('/api/errors')).json();
    document.getElementById('setup-result').textContent = JSON.stringify({
      login_status: lr.status,
      unique_count: (errors.items || []).length,
    });
  } catch (err) {
    document.getElementById('setup-result').textContent =
      JSON.stringify({error: String(err)});
  }
}
run();
"""

APP_HOOK = """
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
      const reviewTab = await waitFor(
        () => document.querySelector('[data-tab="review"]'), 8000
      );
      reviewTab.click();
      await waitFor(
        () => document.querySelector('.error-table tbody tr'), 8000
      );
      const table = document.querySelector('.error-table');
      const beforeRows = document.querySelectorAll('.error-table tbody tr').length;
      const headers = Array.from(document.querySelectorAll('.error-table th'))
        .map(item => item.textContent.trim());
      const ignoreButtons = document.querySelectorAll('.btn-ignore').length;
      const oldCards = document.querySelectorAll('.err-card').length;
      const tableBorderCollapse = table ? getComputedStyle(table).borderCollapse : '';
      window.confirm = function () { return true; };
      const ignoreButton = document.querySelector('.btn-ignore');
      if (ignoreButton) ignoreButton.click();
      await waitFor(
        () => document.querySelectorAll('.error-table tbody tr').length < beforeRows,
        8000
      );
      const afterRows = document.querySelectorAll('.error-table tbody tr').length;
      const result = {
        headers: headers,
        before_rows: beforeRows,
        after_rows: afterRows,
        ignore_buttons: ignoreButtons,
        old_cards: oldCards,
        table_border_collapse: tableBorderCollapse,
      };
      const pre = document.createElement('pre');
      pre.id = 'error-table-test-result';
      pre.textContent = JSON.stringify(result);
      document.body.appendChild(pre);
    } catch (err) {
      const pre = document.createElement('pre');
      pre.id = 'error-table-test-result';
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

    temp_dir = tempfile.mkdtemp(prefix="ea_error_table_browser_")
    try:
        R.copy_tree(temp_dir)
        sentence_dir = os.path.join(temp_dir, "Sentence_Agent")
        static_dir = os.path.join(sentence_dir, "static")
        with open(os.path.join(static_dir, "public_about.html"), "w", encoding="utf-8") as file:
            file.write(SETUP_PAGE)
        password_js = json.dumps(R.TEST_PW).replace("</", "<\\/")
        with open(os.path.join(static_dir, "__error_table_setup.js"), "w", encoding="utf-8") as file:
            file.write(SETUP_JS.replace("PW", password_js))
        with open(os.path.join(static_dir, "app.js"), "a", encoding="utf-8") as file:
            file.write("\n" + APP_HOOK)

        port = R.free_port()
        password_hash = R.make_password_hash(sentence_dir)
        env = R.server_env(password_hash)
        log_path = os.path.join(temp_dir, "server.log")
        server = R.start_server(sentence_dir, port, env, log_path)
        profile = os.path.join(temp_dir, "chrome_profile")
        base = f"http://127.0.0.1:{port}"
        try:
            setup_dom, _, _ = chrome_dom(base + "/about", profile, budget=10000)
            setup = parse_pre(setup_dom, "setup-result")
            check(
                "ET-B01",
                "临时库制造 3 条同句重复错题后接口只返回 2 条",
                setup is not None and setup.get("login_status") == 200
                and setup.get("unique_count") == 2,
                setup,
            )

            app_dom, _, _ = chrome_dom(base + "/app", profile, budget=15000)
            result = parse_pre(app_dom, "error-table-test-result")
            headers_ok = result is not None and all(
                header in result.get("headers", [])
                for header in ("错误句型", "正确句型", "意思")
            )
            check(
                "ET-B02",
                "真实浏览器错题页显示三列内容表格，不再渲染旧卡片",
                headers_ok and result.get("old_cards") == 0
                and result.get("table_border_collapse") == "collapse",
                result,
            )
            check(
                "ET-B03",
                "表格去重后显示 2 行，点击“不用学”后减少为 1 行",
                result is not None and result.get("before_rows") == 2
                and result.get("ignore_buttons") == 2
                and result.get("after_rows") == 1,
                result,
            )
        finally:
            if server is not None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except Exception:
                    server.kill()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        check("ET-B-EXC", "浏览器测试执行异常", False, repr(exc))
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    passed = sum(1 for case in cases if case["ok"])
    total = len(cases)
    output = {
        "suite": "browser_check_error_table_v2",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "total": total,
        "cases": cases,
    }
    with open(os.path.join(RESULTS_DIR, "browser_check_error_table_v2.json"), "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)
    print(f"\n错题表格真实浏览器测试：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
