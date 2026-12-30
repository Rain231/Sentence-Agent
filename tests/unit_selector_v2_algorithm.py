# -*- coding: utf-8 -*-
"""
V2.0 第四阶段：自适应选句算法测试
================================
覆盖：
  - 五类集中权重与 1000 次固定种子抽样比例
  - 空候选权重转移
  - 最近窗口去重与全量命中回退
  - 已掌握错题排除
  - 新句型/巩固/掌握状态分层
  - 规则评分方向
  - 安全迁移正反例
  - 挑战数据优先与主库回退
  - 调试元数据完整且不进入普通响应

用法：python3 tests/unit_selector_v2_algorithm.py
"""

import json
import os
import random
import sys
from collections import Counter
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Sentence_Agent"))

import selector as selector_mod  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")
CASES = []


class FakeKB:
    def __init__(self, sentences=None, vocabulary=None, grammar=None, difficult=None):
        self.sentences = sentences or []
        self.vocabulary = vocabulary or []
        self.grammar = grammar or []
        self.difficult = difficult or []


class FakeDB:
    STATE_CONFIG = {"review_interval_days": 14}

    def __init__(self, states=None, errors=None, records=None):
        self.states = states or {}
        self.errors = errors or []
        self.records = records or []

    def get_learning_states(self, mode=None):
        return self.states

    def get_error_bank(self, limit=100):
        return self.errors[:limit]

    def get_records(self, limit=100):
        return self.records[:limit]

    def make_item_key(self, mode="sentence", item_id=None, reference="", question=""):
        if item_id:
            return item_id
        text = " ".join((reference or question or "empty").lower().split())
        return "text:" + text


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:900]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


def sentence(sid, en, zh, chapter="测试"):
    return {"id": sid, "english": en, "chinese": zh, "chapter": chapter}


def state(attempts, correct, *, result="correct", mastered=0, manual=0,
          hints=0, last_hint=0, last_at="2026-12-20T10:00:00", status=None):
    value = {
        "item_key": "",
        "mode": "sentence",
        "attempt_count": attempts,
        "correct_count": correct,
        "consecutive_correct": correct,
        "hint_used_count": hints,
        "last_result": result,
        "last_independent": 1,
        "last_hint_used": last_hint,
        "last_attempt_at": last_at,
        "mastered": mastered,
        "manual_mastered": manual,
    }
    if status is None:
        if manual:
            status = "mastered"
        elif result == "wrong":
            status = "review"
        elif mastered:
            status = "mastered"
        elif attempts == 0:
            status = "unseen"
        elif result == "correct":
            status = "learning"
        else:
            status = "learned"
    value["status"] = status
    return value


def statistical_fixture():
    sentences = []
    states = {}
    errors = []

    for index in range(40):
        sid = f"R{index:03d}"
        en = f"She reviews weak item {index} carefully."
        zh = f"她认真复习薄弱题 {index}。"
        sentences.append(sentence(sid, en, zh, "复习"))
        states[sid] = state(4, 1, result="wrong", last_at="2026-12-27T10:00:00")
        errors.append({
            "id": index + 1,
            "date": "2026-12-27T10:00:00",
            "question": zh,
            "reference": en,
            "error_types": json.dumps(["语法"], ensure_ascii=False),
            "mastered": 0,
        })

    mastered_sid = "M001"
    mastered_en = "She likes mastered tea."
    sentences.append(sentence(mastered_sid, mastered_en, "她喜欢已经掌握的茶。", "复习"))
    states[mastered_sid] = state(
        5, 5, mastered=1, manual=1, last_at="2026-12-27T10:00:00"
    )
    errors.append({
        "id": 999,
        "date": "2026-12-27T10:00:00",
        "question": "她喜欢已经掌握的茶。",
        "reference": mastered_en,
        "error_types": "[]",
        "mastered": 1,
    })

    for index in range(80):
        sid = f"C{index:03d}"
        en = f"We have consolidation item {index}."
        zh = f"我们有巩固物品 {index}。"
        sentences.append(sentence(sid, en, zh, f"章节{index % 8}"))
        states[sid] = state(3, 2, last_at="2026-12-24T10:00:00")

    for index in range(120):
        sid = f"N{index:03d}"
        en = f"I want new item {index}."
        zh = f"我想要新物品 {index}。"
        sentences.append(sentence(sid, en, zh, f"章节{index % 12}"))

    difficult = []
    for index in range(24):
        difficult.append({
            "id": f"F{index:03d}",
            "chinese": f"挑战句 {index}。",
            "suggestion": f"This is challenge sentence number {index}.",
            "chapter": "综合挑战",
        })

    return FakeKB(sentences=sentences, difficult=difficult), FakeDB(states, errors)


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    fixed_now = datetime(2026, 12, 28, 12, 0, 0)

    try:
        # A2-01 配置集中且总和正确
        weights = selector_mod.TopicSelector.TRAINING_WEIGHTS
        expected = {
            "review": 0.35,
            "consolidation": 0.25,
            "new": 0.20,
            "transfer": 0.15,
            "challenge": 0.05,
        }
        check(
            "A2-01",
            "五类初始权重集中配置且总和为 1",
            weights == expected and abs(sum(weights.values()) - 1.0) < 1e-9,
            weights,
        )

        # A2-02..03 1000 次比例、去重、已掌握排除
        kb, db = statistical_fixture()
        sel = selector_mod.TopicSelector(
            kb, db, now_func=lambda: fixed_now, rng=random.Random(20261228)
        )
        counts = Counter()
        ids = []
        dedup_fallbacks = 0
        for _ in range(1000):
            result = sel.select("sentence")
            meta = sel.get_last_selection_meta()
            counts[meta["training_type"]] += 1
            ids.append(result["sentence_id"])
            dedup_fallbacks += int(bool(meta["dedup_fallback"]))

        ratios = {key: counts[key] / 1000.0 for key in expected}
        ratio_ok = all(abs(ratios[key] - expected[key]) <= 0.05 for key in expected)
        check(
            "A2-02",
            "1000 次固定种子抽样近似符合 35/25/20/15/5 比例",
            ratio_ok,
            {"counts": dict(counts), "ratios": ratios},
        )

        window_duplicates = 0
        for index, item_id in enumerate(ids):
            if item_id in ids[max(0, index - sel.RECENT_WINDOW):index]:
                window_duplicates += 1
        check(
            "A2-03",
            "候选充足时最近 10 题窗口无重复，已掌握错题不进入复习",
            window_duplicates == 0
            and "M001" not in ids
            and dedup_fallbacks == 0,
            {
                "window_duplicates": window_duplicates,
                "mastered_selected": "M001" in ids,
                "dedup_fallbacks": dedup_fallbacks,
            },
        )

        # A2-04 空类别配额转移
        tiny_kb = FakeKB(sentences=[
            sentence("X1", "I want coffee.", "我想要咖啡。", "一"),
            sentence("X2", "I need water.", "我需要水。", "二"),
            sentence("X3", "I know this.", "我知道这个。", "三"),
            sentence("X4", "I like books.", "我喜欢书。", "四"),
        ])
        tiny_sel = selector_mod.TopicSelector(
            tiny_kb, FakeDB(), now_func=lambda: fixed_now, rng=random.Random(1)
        )
        candidates = {
            "review": [],
            "consolidation": [],
            "new": [{"sentence_id": "X1"}],
            "transfer": [],
            "challenge": [{"sentence_id": "X2"}],
        }
        selected_type, effective, transferred = tiny_sel._choose_training_type(candidates)
        expected_effective = {"new": 0.8, "challenge": 0.2}
        check(
            "A2-04",
            "空候选类型的权重按比例转给可用类型",
            selected_type in {"new", "challenge"}
            and abs(effective["new"] - expected_effective["new"]) < 1e-9
            and abs(effective["challenge"] - expected_effective["challenge"]) < 1e-9
            and set(transferred) == {"review", "consolidation", "transfer"},
            {"selected": selected_type, "effective": effective, "transferred": transferred},
        )

        # A2-05 最近窗口全命中时回退
        tiny_sel._history_seeded = True
        tiny_sel._recent_ids.extend(["X1", "X2"])
        pool = [
            tiny_sel._pack_sentence(item, "已学巩固")
            for item in tiny_kb.sentences[:2]
        ]
        picked, _, _, fallback = tiny_sel._choose_scored_candidate(
            pool, "consolidation", {
                "now": fixed_now,
                "target_difficulty": 0.5,
                "recent_chapters": Counter(),
            }
        )
        check(
            "A2-05",
            "所选类型全部命中最近窗口时允许回退并标记 dedup_fallback",
            picked["sentence_id"] in {"X1", "X2"} and fallback is True,
            {"picked": picked["sentence_id"], "dedup_fallback": fallback},
        )

        # A2-06 新句型/巩固/掌握状态分层
        kb_new = FakeKB(sentences=[
            sentence("U0", "I want zero.", "我想要零。"),
            sentence("U1", "I want one.", "我想要一。"),
            sentence("U2", "I want two.", "我想要二。"),
            sentence("U3", "I want mastered.", "我想要掌握。"),
        ])
        states_new = {
            "U1": state(1, 1),
            "U2": state(2, 2),
            "U3": state(1, 1, mastered=1),
        }
        new_sel = selector_mod.TopicSelector(
            kb_new, FakeDB(states_new), now_func=lambda: fixed_now
        )
        state_by_sentence = {
            item["id"]: new_sel._state_for_item(item, states_new)
            for item in kb_new.sentences
        }
        new_items, consolidation = new_sel._build_main_pools(
            kb_new.sentences, state_by_sentence, set()
        )
        new_ids = {item["sentence_id"] for item in new_items}
        consolidation_ids = {item["sentence_id"] for item in consolidation}
        check(
            "A2-06",
            "0～1 次记录进入新句型，2 次及已掌握进入巩固",
            new_ids == {"U0", "U1"} and consolidation_ids == {"U2", "U3"},
            {"new": new_ids, "consolidation": consolidation_ids},
        )

        variant_id = "U2:variant:They"
        variant_states = {
            variant_id: state(5, 4, last_at="2026-12-26T10:00:00"),
        }
        variant_state_sel = selector_mod.TopicSelector(
            kb_new, FakeDB(variant_states), now_func=lambda: fixed_now
        )
        matched_variant_state = variant_state_sel._state_for_item({
            "sentence_id": variant_id,
            "reference": "They want two.",
            "question": "他们想要二。",
        }, variant_states)
        check(
            "A2-16",
            "迁移题使用 sentence_id 也能匹配自己的 learning_state",
            matched_variant_state.get("attempt_count") == 5,
            matched_variant_state,
        )

        # A2-07 已掌握错题与手动掌握题均排除出复习
        kb_review = FakeKB(sentences=[
            sentence("R1", "She likes tea.", "她喜欢茶。"),
            sentence("R2", "She likes coffee.", "她喜欢咖啡。"),
        ])
        errors = [
            {"id": 1, "date": "2026-12-27", "question": "她喜欢茶。",
             "reference": "She likes tea.", "error_types": "[]", "mastered": 1},
            {"id": 2, "date": "2026-12-27", "question": "她喜欢咖啡。",
             "reference": "She likes coffee.", "error_types": "[]", "mastered": 0},
        ]
        states_review = {"R2": state(3, 0, result="wrong", manual=1)}
        review_sel = selector_mod.TopicSelector(
            kb_review, FakeDB(states_review, errors), now_func=lambda: fixed_now
        )
        review_items = review_sel._recent_error_questions()
        check(
            "A2-07",
            "mastered=1 或 manual_mastered=1 的题不进入复习候选",
            review_items == [],
            [item["sentence_id"] for item in review_items],
        )

        # A2-08 评分：低正确率+提示 高于 高正确率
        score_sel = selector_mod.TopicSelector(
            kb_new, FakeDB(), now_func=lambda: fixed_now
        )
        base_item = score_sel._pack_sentence(kb_new.sentences[0], "已学巩固")
        low_item = score_sel._with_meta(base_item, {
            "state": state(10, 2, hints=4, last_hint=1, status="learning"),
            "complexity": 0.4,
        })
        high_item = score_sel._with_meta(base_item, {
            "state": state(10, 9, hints=0, last_hint=0, status="learning"),
            "complexity": 0.4,
        })
        context = {
            "now": fixed_now,
            "target_difficulty": 0.5,
            "recent_chapters": Counter(),
        }
        low_score, low_reasons = score_sel._score_candidate(
            low_item, "consolidation", context
        )
        high_score, _ = score_sel._score_candidate(
            high_item, "consolidation", context
        )
        factors = {reason["factor"] for reason in low_reasons}
        check(
            "A2-08",
            "低历史正确率与使用提示会提高复习巩固优先级",
            low_score > high_score
            and {"historical_accuracy", "hint_used"}.issubset(factors),
            {"low": low_score, "high": high_score, "factors": sorted(factors)},
        )

        # A2-09 评分：章节均衡与难度拟合
        close_item = score_sel._with_meta(base_item, {
            "state": {}, "complexity": 0.5,
        })
        far_item = score_sel._with_meta({
            **base_item, "chapter": "热门章节",
        }, {
            "state": {}, "complexity": 0.95,
        })
        balance_context = {
            "now": fixed_now,
            "target_difficulty": 0.5,
            "recent_chapters": Counter({"热门章节": 2}),
        }
        close_score, close_reasons = score_sel._score_candidate(
            close_item, "new", balance_context
        )
        far_score, far_reasons = score_sel._score_candidate(
            far_item, "new", balance_context
        )
        close_factors = {reason["factor"] for reason in close_reasons}
        far_factors = {reason["factor"] for reason in far_reasons}
        check(
            "A2-09",
            "评分奖励难度接近目标与未集中章节，惩罚热门章节",
            close_score > far_score
            and "chapter_balance" in close_factors
            and "chapter_concentration" in far_factors
            and "difficulty_fit" in close_factors,
            {
                "close": close_score,
                "far": far_score,
                "close_factors": sorted(close_factors),
                "far_factors": sorted(far_factors),
            },
        )

        # A2-10..13 迁移规则正反例
        variant_sel = selector_mod.TopicSelector(kb_new, FakeDB())
        unsafe = sentence("V1", "I need another sheet.", "我需要另一张纸。")
        safe_past = sentence("V2", "I visited a museum.", "我参观了一个博物馆。")
        unsafe_subject = variant_sel._safe_variant(unsafe)
        safe_subject = variant_sel._safe_variant(safe_past)
        check(
            "A2-10",
            "I need 不误判为过去式；真实过去式 I visited 可安全迁移",
            unsafe_subject is None
            and safe_subject is not None
            and safe_subject["reference"] == "She visited a museum.",
            {"unsafe": unsafe_subject, "safe": safe_subject},
        )

        yes_no_source = sentence("V3", "She likes tea.", "她喜欢茶。")
        variants = variant_sel._variant_candidates(yes_no_source)
        yes_no = next(
            (item for item, rule in variants if rule.startswith("yes_no:")),
            None,
        )
        check(
            "A2-11",
            "单句一般疑问迁移正确处理第三人称与中文“吗”",
            yes_no is not None
            and yes_no["reference"] == "Does she like tea?"
            and yes_no["question"] == "她喜欢茶吗？",
            yes_no,
        )

        be_source = sentence("V4", "We are friends.", "我们是朋友。")
        be_variants = variant_sel._variant_candidates(be_source)
        negative = next(
            (item for item, rule in be_variants if rule == "be:affirmative->negative"),
            None,
        )
        check(
            "A2-12",
            "be 动词否定迁移同步英文与中文",
            negative is not None
            and negative["reference"] == "We are not friends."
            and negative["question"] == "我们不是朋友。",
            negative,
        )

        multi = sentence(
            "V5",
            "It smells terrible in the fridge. Cover your nose.",
            "冰箱里好难闻，捂住你的鼻子。",
        )
        multi_rules = [rule for _, rule in variant_sel._variant_candidates(multi)]
        scene = sentence(
            "V6",
            "I visited universities in the US last summer.",
            "我去年夏天在美国参观大学。",
        )
        scene_variants = variant_sel._variant_candidates(scene)
        scene_only = [
            (item, rule) for item, rule in scene_variants
            if rule.startswith("scene:")
        ]
        check(
            "A2-13",
            "多句不生成跨句疑问；场景只做不破坏时态的安全替换",
            not any(rule.startswith("yes_no:") for rule in multi_rules)
            and len(scene_only) == 1
            and "in China" in scene_only[0][0]["reference"]
            and "next summer" not in scene_only[0][0]["reference"],
            {"multi_rules": multi_rules, "scene": scene_variants},
        )

        # A2-14 挑战优先有效 difficult，无效数据回退复杂句
        main_sentences = [
            sentence(f"L{index}", ("word " * (5 + index)).strip() + ".", f"句{index}。")
            for index in range(10)
        ]
        valid_kb = FakeKB(
            sentences=main_sentences,
            difficult=[{
                "id": "D1",
                "chinese": "有效挑战。",
                "suggestion": "This is a valid challenge sentence.",
            }],
        )
        valid_sel = selector_mod.TopicSelector(valid_kb, FakeDB())
        valid_items, valid_info = valid_sel._build_challenge_candidates(
            main_sentences, {}, set()
        )
        invalid_kb = FakeKB(
            sentences=main_sentences,
            difficult=[{
                "id": "D2",
                "chinese": "want 与 let 的用法区别",
                "suggestion": "want 后接 to do；let 后接动词原形",
            }],
        )
        invalid_sel = selector_mod.TopicSelector(invalid_kb, FakeDB())
        fallback_items, fallback_info = invalid_sel._build_challenge_candidates(
            main_sentences, {}, set()
        )
        check(
            "A2-14",
            "有效 difficult 优先；语法说明不会冒充英文句子并回退主库复杂句",
            valid_items[0]["sentence_id"] == "difficult:D1"
            and valid_info["source"] == "difficult_json"
            and fallback_info["source"] == "sentence_complexity_fallback"
            and fallback_info["fallback_used"] is True
            and fallback_info["difficult_rejected"] == 1
            and len(fallback_items) == 2
            and all(item["sentence_id"].startswith("L") for item in fallback_items),
            {"valid": valid_info, "fallback": fallback_info},
        )

        # A2-15 可观测元数据与普通响应隔离
        meta_sel = selector_mod.TopicSelector(
            kb, db, now_func=lambda: fixed_now, rng=random.Random(7)
        )
        public = meta_sel.select("sentence")
        meta = meta_sel.get_last_selection_meta()
        required_meta = {
            "item_id", "training_type", "training_label", "candidate_source",
            "score", "score_reasons", "dedup_fallback", "quota_transfer",
            "quota_transferred_from", "configured_weights", "effective_weights",
            "candidate_count",
        }
        check(
            "A2-15",
            "选题元数据字段完整，普通响应不泄漏内部调试键",
            required_meta.issubset(meta)
            and meta["item_id"] == public["sentence_id"]
            and not any(key.startswith("_") for key in public),
            {"meta_keys": sorted(meta), "public_keys": sorted(public)},
        )

    except Exception as exc:
        import traceback
        traceback.print_exc()
        check("A2-EXC", "算法测试执行异常", False, repr(exc))

    passed = sum(1 for case in CASES if case["ok"])
    total = len(CASES)
    output = {
        "suite": "unit_selector_v2_algorithm",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed,
        "total": total,
        "cases": CASES,
    }
    with open(os.path.join(RESULTS_DIR, "unit_selector_v2_algorithm.json"), "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)
    print(f"\nV2.0 自适应选句算法测试结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
