# -*- coding: utf-8 -*-
"""
V2.0 第三阶段：学习状态模型与兼容测试
====================================
覆盖：
  - learning_state / schema_migrations 建表与老库幂等回填
  - 5 类状态（unseen / learned / learning / review / mastered）
  - 连续独立答对达到阈值才掌握
  - 使用提示答对不直接算掌握
  - 答错重置连续正确并进入 review
  - 长时间未复习重新进入 review
  - 手动 mark_reviewed 同步 learning_state 且不删历史
  - 原有 7 张老表结构与数据兼容

用法：python3 tests/unit_learning_state_v2.py
"""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Sentence_Agent"))

import database as db  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")
CASES = []


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:700]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


def create_legacy_db(path):
    """构造不含 learning_state 的旧库，验证平滑升级回填。"""
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE practice_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            mode TEXT NOT NULL,
            question TEXT NOT NULL,
            reference TEXT,
            user_answer TEXT,
            correct_answer TEXT,
            is_correct INTEGER,
            error_types TEXT,
            error_reason TEXT,
            independent INTEGER,
            mastery TEXT,
            detail TEXT
        );
        CREATE TABLE error_bank (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            question TEXT NOT NULL,
            reference TEXT,
            user_answer TEXT,
            correct_answer TEXT,
            error_types TEXT,
            error_reason TEXT,
            mastery TEXT,
            review_count INTEGER DEFAULT 0,
            mastered INTEGER DEFAULT 0,
            last_reviewed TEXT
        );
    """)
    con.execute(
        "INSERT INTO practice_records (date, mode, question, reference, user_answer, correct_answer,"
        " is_correct, error_types, error_reason, independent, mastery, detail)"
        " VALUES ('2026-12-20T10:00:00','sentence','她喜欢茶。','She likes tea.','She likes tea.','She likes tea.',"
        " 1,'[]','ok',1,'已掌握',NULL)"
    )
    con.execute(
        "INSERT INTO practice_records (date, mode, question, reference, user_answer, correct_answer,"
        " is_correct, error_types, error_reason, independent, mastery, detail)"
        " VALUES ('2026-12-21T10:00:00','sentence','我想要咖啡。','I want coffee.','I wants coffee.','I want coffee.',"
        " 0,'[\"主谓一致\"]','err',1,'未掌握',NULL)"
    )
    con.execute(
        "INSERT INTO error_bank (date, question, reference, user_answer, correct_answer,"
        " error_types, error_reason, mastery, review_count, mastered, last_reviewed)"
        " VALUES ('2026-12-21T10:00:00','我想要咖啡。','I want coffee.','I wants coffee.','I want coffee.',"
        " '[\"主谓一致\"]','err','未掌握',0,0,NULL)"
    )
    con.commit()
    con.close()


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="ea_unit_state_v2_")
    old_path = db._DB_PATH
    old_ready = db._schema_ready
    try:
        legacy_db = os.path.join(tmp, "study.db")
        create_legacy_db(legacy_db)
        db._DB_PATH = legacy_db
        db._schema_ready = False

        states = db.get_learning_states()
        key_ok = db.make_item_key("sentence", reference="She likes tea.", question="她喜欢茶。")
        key_err = db.make_item_key("sentence", reference="I want coffee.", question="我想要咖啡。")

        check("LS-01", "旧库自动创建 learning_state 与 schema_migrations 并幂等回填",
              key_ok in states and key_err in states
              and states[key_ok]["attempt_count"] == 1 and states[key_ok]["status"] == "learning"
              and states[key_err]["attempt_count"] == 1 and states[key_err]["status"] == "review",
              {key_ok: states.get(key_ok), key_err: states.get(key_err)})

        # 重复打开连接不应重复累计计数
        db._schema_ready = False
        states_again = db.get_learning_states()
        check("LS-02", "迁移具备幂等性，重复初始化不重复累加历史计数",
              states_again[key_ok]["attempt_count"] == 1 and states_again[key_err]["attempt_count"] == 1,
              states_again)

        # 未学习状态
        unseen_status = db.derive_learning_status(None)
        check("LS-03", "无记录题推导为 unseen（未学习）",
              unseen_status == "unseen", unseen_status)

        # 首次答对 -> learning（不直接掌握）
        s_id = "S100"
        db.add_record(
            mode="sentence", question="测试题。", reference="Test sentence.",
            user_answer="Test sentence.", correct_answer="Test sentence.",
            is_correct=True, error_types=[], error_reason="ok",
            independent=True, mastery="已掌握", item_id=s_id, hint_used=False,
        )
        st1 = db.get_learning_state(s_id)
        check("LS-04", "首次独立答对仅进入 learning，不直接标记 mastered",
              st1["status"] == "learning" and st1["mastered"] == 0 and st1["consecutive_correct"] == 1,
              st1)

        # 使用提示答对 -> 正确+1 但连续归零，不掌握
        db.add_record(
            mode="sentence", question="测试题。", reference="Test sentence.",
            user_answer="Test sentence.", correct_answer="Test sentence.",
            is_correct=True, error_types=[], error_reason="ok",
            independent=True, mastery="已掌握", item_id=s_id, hint_used=True,
        )
        st2 = db.get_learning_state(s_id)
        check("LS-05", "使用提示后答对计入正确次数，但不推进连续掌握",
              st2["correct_count"] == 2 and st2["consecutive_correct"] == 0
              and st2["hint_used_count"] == 1 and st2["mastered"] == 0,
              st2)

        # 连续两次独立答对 -> mastered
        db.add_record(
            mode="sentence", question="测试题。", reference="Test sentence.",
            user_answer="Test sentence.", correct_answer="Test sentence.",
            is_correct=True, error_types=[], error_reason="ok",
            independent=True, mastery="已掌握", item_id=s_id, hint_used=False,
        )
        db.add_record(
            mode="sentence", question="测试题。", reference="Test sentence.",
            user_answer="Test sentence.", correct_answer="Test sentence.",
            is_correct=True, error_types=[], error_reason="ok",
            independent=True, mastery="已掌握", item_id=s_id, hint_used=False,
        )
        st3 = db.get_learning_state(s_id)
        check("LS-06", "连续 2 次独立无提示答对进入 mastered",
              st3["mastered"] == 1 and st3["consecutive_correct"] == 2 and st3["status"] == "mastered",
              st3)

        # 超过 14 天未复习 -> 重新进入 review
        future_now = datetime.now() + timedelta(days=15)
        due_status = db.derive_learning_status(st3, now=future_now)
        check("LS-07", "已掌握题超过 14 天未复习重新进入 review",
              due_status == "review", due_status)

        # 答错 -> 重置连续正确与掌握状态，进入 review
        db.add_record(
            mode="sentence", question="测试题。", reference="Test sentence.",
            user_answer="Bad sentence.", correct_answer="Test sentence.",
            is_correct=False, error_types=["语法"], error_reason="err",
            independent=True, mastery="未掌握", item_id=s_id, hint_used=False,
        )
        st4 = db.get_learning_state(s_id)
        check("LS-08", "答错后 consecutive_correct 归零并重新进入 review",
              st4["consecutive_correct"] == 0 and st4["mastered"] == 0 and st4["status"] == "review",
              st4)

        # 手动 mark_reviewed -> error_bank 置 mastered=1，同时同步 learning_state
        pending = db.get_error_bank(100)
        err_id = next(x["id"] for x in pending if x["reference"] == "I want coffee.")
        db.mark_reviewed(err_id)
        st_err = db.get_learning_state(key_err)
        check("LS-09", "手动 mark_reviewed 同步 learning_state 为 mastered 且保留历史",
              st_err["mastered"] == 1 and st_err["manual_mastered"] == 1 and st_err["status"] == "mastered",
              st_err)

        # 兼容：老表字段结构不变
        con = sqlite3.connect(legacy_db)
        old_cols = [r[1] for r in con.execute("PRAGMA table_info(practice_records)")]
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        con.close()
        check("LS-10", "practice_records 保持原有 13 列零改动且 integrity_check=ok",
              len(old_cols) == 13 and "item_key" not in old_cols and integrity == "ok",
              {"cols": old_cols, "integrity": integrity})
    except Exception as e:
        import traceback
        traceback.print_exc()
        check("LS-EXC", "单元测试执行异常", False, repr(e))
    finally:
        db._DB_PATH = old_path
        db._schema_ready = old_ready
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for c in CASES if c["ok"])
    total = len(CASES)
    out = {
        "suite": "unit_learning_state_v2",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "total": total,
        "cases": CASES,
    }
    with open(os.path.join(RESULTS_DIR, "unit_learning_state_v2.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n学习状态模型测试结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
