# -*- coding: utf-8 -*-
"""
V2.0 选句引擎单元测试
====================
覆盖第二阶段修复项：
  - 去重窗口生效
  - 候选不足时安全回退
  - 已掌握错题不进入复习候选
  - 空题库安全返回
  - 主语迁移安全校验
  - 原 API 响应结构兼容

用法：python3 tests/unit_selector_v2.py
"""

import json
import os
import shutil
import sys
import tempfile
from collections import deque
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Sentence_Agent"))
sys.path.insert(0, ROOT)

import selector as selector_mod  # noqa: E402
import database as database_mod  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")
CASES = []


class FakeKB:
    def __init__(self, sentences=None, vocabulary=None, grammar=None, difficult=None):
        self.sentences = sentences or []
        self.vocabulary = vocabulary or []
        self.grammar = grammar or []
        self.difficult = difficult or []


class FakeDB:
    def __init__(self, errors=None, records=None):
        self.errors = errors or []
        self.records = records or []

    def get_error_bank(self, limit=100):
        return self.errors[:limit]

    def get_records(self, limit=100):
        return self.records[:limit]


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:700]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


def base_sentences():
    return [
        {"id": "S1", "english": "I want coffee.", "chinese": "我想要咖啡。", "chapter": "want 结构"},
        {"id": "S2", "english": "She likes tea.", "chinese": "她喜欢茶。", "chapter": "食物"},
        {"id": "S3", "english": "We are friends.", "chinese": "我们是朋友。", "chapter": "其他"},
        {"id": "S4", "english": "I visited a lot of universities in the US last summer.",
         "chinese": "我去年夏天在美国参观了很多大学。", "chapter": "过去式"},
    ]


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="ea_unit_selector_v2_")
    try:
        # ---------- S2-01 响应字段兼容 ----------
        kb = FakeKB(base_sentences())
        sel = selector_mod.TopicSelector(kb, FakeDB())
        packed = sel._pack_sentence(kb.sentences[0], "已学")
        check("S2-01", "sentence 响应保持 mode/question/reference/chapter/tag/sentence_id",
              all(k in packed for k in
                  ("mode", "question", "reference", "chapter", "tag", "sentence_id")),
              packed)

        # ---------- S2-02..05 主语迁移安全校验 ----------
        check("S2-02", "I want -> 不生成主谓不一致的 She want",
              sel._safe_variant(kb.sentences[0]) is None, sel._safe_variant(kb.sentences[0]))
        v2 = sel._safe_variant(kb.sentences[1])
        check("S2-03", "She likes -> He likes 且中文同步",
              v2 is not None and v2["reference"] == "He likes tea."
              and v2["question"] == "他喜欢茶。", v2)
        v3 = sel._safe_variant(kb.sentences[2])
        check("S2-04", "We are -> They are 且中文同步",
              v3 is not None and v3["reference"] == "They are friends."
              and v3["question"] == "他们是朋友。", v3)
        v4 = sel._safe_variant(kb.sentences[3])
        check("S2-05", "I visited（过去式）-> She visited 且中文同步",
              v4 is not None and v4["reference"].startswith("She visited")
              and v4["question"].startswith("她去年夏天"), v4)

        # ---------- S2-06..08 去重与回退 ----------
        sel._history_seeded = True
        sel._recent_ids = deque(["S1"], maxlen=10)
        pool = [sel._pack_sentence(s, "已学") for s in kb.sentences]
        picked = sel._pick_candidate(pool, [])
        check("S2-06", "最近窗口内的题不会被再次选中",
              picked["sentence_id"] != "S1", picked)

        sel2 = selector_mod.TopicSelector(kb, FakeDB())
        sel2._history_seeded = True
        sel2._recent_ids = deque(maxlen=10)
        seen = []
        for _ in range(3):
            item = sel2._pick_candidate(pool, [])
            seen.append(item["sentence_id"])
        check("S2-07", "候选充足时连续 3 题不重复",
              len(set(seen)) == 3, seen)

        sel3 = selector_mod.TopicSelector(kb, FakeDB())
        sel3._history_seeded = True
        sel3._recent_ids = deque(["S1", "S2", "S3", "S4"], maxlen=10)
        fallback_item = sel3._pick_candidate(pool, [])
        check("S2-08", "候选全部命中最近窗口时允许回退且不崩溃",
              fallback_item is not None and "sentence_id" in fallback_item, fallback_item)

        # ---------- S2-09 空题库安全返回 ----------
        empty_sel = selector_mod.TopicSelector(FakeKB(), FakeDB())
        empty_result = empty_sel.select("sentence")
        check("S2-09", "主库为空时返回可读错误而不是崩溃",
              isinstance(empty_result, dict) and empty_result.get("error"), empty_result)

        # ---------- S2-10 非法 mode ----------
        bad_mode = selector_mod.TopicSelector(kb, FakeDB()).select("bogus")
        check("S2-10", "非法 mode 返回明确错误",
              bad_mode.get("error") and "mode" in bad_mode["error"], bad_mode)

        # ---------- S2-11 无错题仍能正常出题 ----------
        no_err_sel = selector_mod.TopicSelector(kb, FakeDB())
        ok = True
        modes = set()
        for _ in range(100):
            item = no_err_sel.select("sentence")
            if not isinstance(item, dict) or item.get("error"):
                ok = False
                break
            modes.add(item.get("mode"))
        check("S2-11", "无错题时连续 100 次出题不异常且返回 sentence",
              ok and modes == {"sentence"}, modes)

        # ---------- S2-12 连续多次无死循环 ----------
        many_sel = selector_mod.TopicSelector(kb, FakeDB())
        ids = set()
        for _ in range(500):
            item = many_sel.select("sentence")
            if isinstance(item, dict) and not item.get("error"):
                ids.add(item.get("sentence_id"))
        check("S2-12", "连续 500 次抽样无死循环且能覆盖多题",
              len(ids) >= 2, f"unique={len(ids)}")

        # ---------- S2-13 已掌握错题不进入复习候选 ----------
        tmp_db = os.path.join(tmpdir, "study.db")
        old_path = database_mod._DB_PATH
        old_schema = database_mod._schema_ready
        database_mod._DB_PATH = tmp_db
        database_mod._schema_ready = False
        try:
            database_mod.add_record(
                mode="sentence", question="她喜欢茶。", reference="She likes tea.",
                user_answer="She like tea.", correct_answer="She likes tea.",
                is_correct=False, error_types=["主谓一致"], error_reason="third person",
                independent=True, mastery="未掌握",
            )
            database_mod.add_record(
                mode="sentence", question="我们是朋友。", reference="We are friends.",
                user_answer="We is friends.", correct_answer="We are friends.",
                is_correct=False, error_types=["be 动词"], error_reason="plural be",
                independent=True, mastery="未掌握",
            )
            pending = database_mod.get_error_bank(100)
            tea_id = next(x["id"] for x in pending if x["reference"] == "She likes tea.")
            database_mod.mark_reviewed(tea_id)
            kb2 = FakeKB([
                {"id": "S2", "english": "She likes tea.", "chinese": "她喜欢茶。", "chapter": "食物"},
                {"id": "S3", "english": "We are friends.", "chinese": "我们是朋友。", "chapter": "其他"},
            ])
            db_selector = selector_mod.TopicSelector(kb2, database_mod)
            db_selector._history_seeded = True
            review_items = db_selector._recent_error_questions()
            refs = [x["reference"] for x in review_items]
            check("S2-13", "已掌握错题不会进入 selector 复习候选",
                  "She likes tea." not in refs and "We are friends." in refs, refs)
        finally:
            database_mod._DB_PATH = old_path
            database_mod._schema_ready = old_schema

    except Exception as e:
        import traceback
        traceback.print_exc()
        check("S2-EXC", "单元测试执行异常", False, repr(e))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    passed = sum(1 for c in CASES if c["ok"])
    total = len(CASES)
    out = {
        "suite": "unit_selector_v2",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "total": total,
        "cases": CASES,
    }
    with open(os.path.join(RESULTS_DIR, "unit_selector_v2.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n选句引擎单元测试结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
