# -*- coding: utf-8 -*-
"""
错题表格、去重与“不用学”回归测试
================================
覆盖：
  - 相同“正确句型 + 意思”的重复错题只展示一条
  - 复习一次会清除同组重复记录
  - “不用学”后从错题列表和选句候选中永久排除
  - 之后再次答错也不会重新进入待复习列表
  - 前端使用表格展示错误句型/正确句型/意思

用法：python3 tests/unit_error_table_v2.py
"""

import json
import os
import shutil
import sys
import tempfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Sentence_Agent"))

import database as db  # noqa: E402
from selector import TopicSelector  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")
CASES = []


class FakeKB:
    def __init__(self, sentences):
        self.sentences = sentences
        self.vocabulary = []
        self.grammar = []
        self.difficult = []


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:900]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


def add_wrong(question, reference, answer, item_id):
    return db.add_record(
        mode="sentence",
        question=question,
        reference=reference,
        user_answer=answer,
        correct_answer=reference,
        is_correct=False,
        error_types=["语法"],
        error_reason="测试",
        independent=True,
        mastery="未掌握",
        item_id=item_id,
    )


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    temp_dir = tempfile.mkdtemp(prefix="ea_error_table_")
    old_path = db._DB_PATH
    old_ready = db._schema_ready
    try:
        db._DB_PATH = os.path.join(temp_dir, "study.db")
        db._schema_ready = False

        add_wrong("她喜欢茶。", "She likes tea.", "She like tea.", "S100")
        add_wrong("她喜欢茶。", "She likes tea.", "She likes teas.", "S100")
        add_wrong("她喜欢茶。", "She likes tea.", "She like teas.", "S100")
        add_wrong("她喜欢咖啡。", "She likes coffee.", "She like coffee.", "S200")

        raw = db.get_error_bank(limit=100)
        unique = db.get_error_bank_unique(limit=100)
        check(
            "ET-01",
            "重复错题合并为一条展示，原始历史仍保留",
            len(raw) == 4 and len(unique) == 2,
            {"raw": len(raw), "unique": len(unique)},
        )

        tea = next(row for row in unique if row["reference"] == "She likes tea.")
        coffee = next(row for row in unique if row["reference"] == "She likes coffee.")
        check(
            "ET-02",
            "合并后保留最新错误回答作为表格操作代表",
            tea["user_answer"] == "She like teas.",
            tea.get("user_answer"),
        )

        db.mark_reviewed(tea["id"])
        con = db.get_db()
        tea_rows = con.execute(
            "SELECT review_count, mastered FROM error_bank WHERE reference=?",
            ("She likes tea.",)).fetchall()
        con.close()
        check(
            "ET-03",
            "复习一次会同时清除同组重复错题，避免复习后再次出现",
            len(tea_rows) == 3
            and all(row["mastered"] == 1 and row["review_count"] == 1 for row in tea_rows),
            [dict(row) for row in tea_rows],
        )

        add_wrong("她喜欢咖啡。", "She likes coffee.", "She likes coffees.", "S200")
        unique_coffee = next(
            row for row in db.get_error_bank_unique(100)
            if row["reference"] == "She likes coffee."
        )
        db.ignore_error(unique_coffee["id"], item_id="S200")
        ignored = db.get_ignored_items()
        check(
            "ET-04",
            "“不用学”会持久化并清除同组重复错题",
            any(row["item_key"] == "S200" for row in ignored)
            and not db.get_error_bank(100),
            {"ignored": ignored, "pending": db.get_error_bank(100)},
        )

        add_wrong("她喜欢咖啡。", "She likes coffee.", "She like coffee again.", "S200")
        con = db.get_db()
        latest = con.execute(
            "SELECT mastered FROM error_bank WHERE user_answer=?",
            ("She like coffee again.",)).fetchone()
        con.close()
        check(
            "ET-05",
            "已标记不用学的句子以后再次答错也不会回到待复习列表",
            latest is not None and latest["mastered"] == 1
            and not db.get_error_bank(100),
            {"latest_mastered": None if latest is None else latest["mastered"],
             "pending": db.get_error_bank(100)},
        )

        kb = FakeKB([
            {"id": "S200", "english": "She likes coffee.",
             "chinese": "她喜欢咖啡。", "chapter": "食物"},
            {"id": "S300", "english": "I want water.",
             "chinese": "我想要水。", "chapter": "食物"},
        ])
        selector = TopicSelector(kb, db)
        selected = [selector.select("sentence").get("sentence_id") for _ in range(60)]
        check(
            "ET-06",
            "选句引擎不会再次抽取标记为不用学的句子",
            "S200" not in selected and selected and all(item == "S300" for item in selected),
            selected[:12],
        )

        with open(os.path.join(ROOT, "Sentence_Agent", "static", "app.js"), encoding="utf-8") as file:
            app_js = file.read()
        with open(os.path.join(ROOT, "Sentence_Agent", "static", "style.css"), encoding="utf-8") as file:
            css = file.read()
        check(
            "ET-07",
            "错题页改为错误句型/正确句型/意思表格，不再使用逐题卡片",
            '<table class="error-table">' in app_js
            and "<th>错误句型</th>" in app_js
            and "<th>正确句型</th>" in app_js
            and "<th>意思</th>" in app_js
            and "err-card" not in app_js
            and ".error-table" in css,
            "missing table markup or old err-card remains",
        )

        check(
            "ET-08",
            "表格操作接入“不用学”接口并在成功后刷新列表",
            "/api/ignore_error" in app_js
            and "data-ignore-id" in app_js
            and "await loadReview()" in app_js,
            "ignore action not wired",
        )
    except Exception as exc:
        import traceback
        traceback.print_exc()
        check("ET-EXC", "测试执行异常", False, repr(exc))
    finally:
        db._DB_PATH = old_path
        db._schema_ready = old_ready
        shutil.rmtree(temp_dir, ignore_errors=True)

    passed = sum(1 for case in CASES if case["ok"])
    total = len(CASES)
    output = {
        "suite": "unit_error_table_v2",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "total": total,
        "cases": CASES,
    }
    with open(os.path.join(RESULTS_DIR, "unit_error_table_v2.json"), "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)
    print(f"\n错题表格与不用学测试结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
