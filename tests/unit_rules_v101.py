# -*- coding: utf-8 -*-
"""
V1.0.1 单元回归：规则评分（K-07）、本地纠错（K-06）、口语模板轮换（K-05）。

用法：
    python3 tests/unit_rules_v101.py
只读导入 Sentence_Agent 的纯逻辑模块，不触碰、不写入 study.db。
"""
import json
import os
import re
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SA = os.path.join(ROOT, "Sentence_Agent")
sys.path.insert(0, SA)
os.environ["DEEPSEEK_API_KEY"] = ""   # 强制走本地模板，避免触发外部调用

import ai_client  # noqa: E402
import ai_service  # noqa: E402

RESULTS = []


def check(case_id, name, ok, detail=""):
    RESULTS.append({"id": case_id, "name": name, "ok": bool(ok),
                    "detail": str(detail)[:500]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{case_id} {name}" +
          ("" if ok else f"  -> {detail}"))


def ev(user, ref, mode="sentence"):
    return ai_client.RuleBasedScorer().evaluate(user, ref, topic_type=mode)


# ---------------------------------------------------------------------------
# K-07：规则评分（不误判正确句、不放过错句、不生成假词形）
# ---------------------------------------------------------------------------
POSITIVE = [
    ("She drinks milk every morning.", "She drinks milk every morning."),
    ("I have a few apples.", "I have a few apples."),
    ("I want something to drink.", "I want something to drink."),
    ("Let us go to school.", "Let us go to school."),
    ("She can drink milk.", "She can drink milk."),
    ("He is like his father.", "He is like his father."),
    ("I like apples.", "I like apples."),
    ("She likes milk.", "She likes milk."),
    ("They have a little water.", "They have a little water."),
    ("He drinks milk every morning.", "He drinks milk every morning."),
    ("She is drinking milk now.", "She is drinking milk now."),
    ("I go to school every day.", "I go to school every day."),
    ("He doesn't like apples.", "He doesn't like apples."),
]

NEGATIVE = [
    ("She drinking milk every morning.", "She drinks milk every morning.",
     ["be 动词"]),
    ("I likes apples.", "I like apples.", ["主谓一致"]),
    ("She drinks milks every morning.", "She drinks milk every morning.",
     ["可数/不可数"]),
    ("He don't like apples.", "He doesn't like apples.", ["主谓一致"]),
    ("He go to school every day.", "He goes to school every day.", ["主谓一致"]),
    ("I am agree.", "I agree.", ["be 动词"]),
    ("I very like apples.", "I like apples very much.", ["漏词"]),
    ("She is drink milk.", "She is drinking milk.", ["be 动词"]),
    ("I want eating apples.", "I want to eat apples.", ["want 用法"]),
    ("I goes to school yesterday.", "I went to school yesterday.", ["主谓一致"]),
    ("She is drinking milk every morning.", "She drinks milk every morning.",
     ["表达不地道"]),
]


def test_k07():
    ok_pos = 0
    for i, (u, r) in enumerate(POSITIVE, 1):
        res = ev(u, r)
        passed = bool(res.correct)
        ok_pos += passed
        check(f"K07-P{i:02d}", f"正确句应判对：{u}", passed,
              f"correct={res.correct} types={res.error_types} expl={res.explanation[:80]}")

    ok_neg = 0
    for i, (u, r, want_types) in enumerate(NEGATIVE, 1):
        res = ev(u, r)
        types = res.error_types or []
        passed = (not res.correct) and set(want_types).issubset(set(types))
        # 不得出现凭空造出的"假词"（旧版 everies / dons）
        fake = bool(re.search(r"\b(everies|dons)\b", res.explanation or ""))
        passed = passed and not fake
        ok_neg += passed
        check(f"K07-N{i:02d}", f"错句应判错：{u}", passed,
              f"correct={res.correct} types={types} expl={res.explanation[:90]}")

    # 特殊：语序错句，不得生成假词形（旧版误报 "she every -> everies"）
    res = ev("She every morning drinks milk.", "She drinks milk every morning.")
    types = res.error_types or []
    ok = (not res.correct) and ("everies" not in res.explanation) \
        and ("主谓一致" not in types)
    check("K07-N12", "语序错句应判错且不产生假词形", ok,
          f"correct={res.correct} types={types} expl={res.explanation[:100]}")

    # 评价完全一致
    res = ev("She drinks milk every morning.", "She drinks milk every morning.")
    check("K07-E01", "完全一致判对", res.correct and res.error_types == [],
          f"correct={res.correct} types={res.error_types}")

    print(f"  正向通过 {ok_pos}/{len(POSITIVE)}；"
          f"反向通过 {ok_neg}/{len(NEGATIVE)}；合计 {ok_pos + ok_neg + 1}/{len(POSITIVE) + len(NEGATIVE) + 1}")


# ---------------------------------------------------------------------------
# K-06：本地纠错 suggest_correction
# ---------------------------------------------------------------------------
CORRECT_CASES = [
    ("I goes to school yesterday", "I went to school yesterday."),
    ("She drinking milk", "She is drinking milk."),
    ("I go to home now", "I go home now."),
    ("He don't like apples", "He doesn't like apples."),
    ("She drinks milks every morning", "She drinks milk every morning."),
    ("I am agree", "I agree."),
    ("I very like apples", "I like apples very much."),
    ("She is drink milk.", "She is drinking milk."),
    ("I want eating apples.", "I want to eat apples."),
]

NO_CORRECTION_CASES = [
    "She every morning drinks milk",
    "I like apples.",
    "She drinks milk every morning.",
]


def test_k06():
    passed = 0
    total = 0
    for i, (raw, want) in enumerate(CORRECT_CASES, 1):
        total += 1
        corrected, zh = ai_client.suggest_correction(raw)
        ok = (corrected == want) and bool(zh) and zh.endswith("。") \
            and "。；" not in zh
        passed += ok
        check(f"K06-C{i:02d}", f"纠错：{raw}", ok,
              f"got={corrected!r} zh={zh[:70]!r}")
        # 幂等：修正后的句子不应再被改写
        c2, z2 = ai_client.suggest_correction(corrected)
        check(f"K06-C{i:02d}-idem", f"二次纠错应无改动：{corrected}", c2 == "" and z2 == "",
              f"got={c2!r}")

    for i, raw in enumerate(NO_CORRECTION_CASES, 1):
        total += 1
        corrected, zh = ai_client.suggest_correction(raw)
        ok = (corrected == "" and zh == "")
        passed += ok
        check(f"K06-N{i:02d}", f"无把握不纠错：{raw}", ok,
              f"got={corrected!r} {zh!r}")

    print(f"  K-06 通过 {passed}/{total}")


# ---------------------------------------------------------------------------
# K-05：口语模板轮换（8 场景；前 8 句互不重复、无连续重复、Level1 至少 5 句）
# ---------------------------------------------------------------------------
def test_k05():
    prompts = ai_service.AIService._SCENE_PROMPTS
    scenes = list(prompts.keys())
    check("K05-00", f"模板场景数为 {len(scenes)}（期望 8）", len(scenes) == 8,
          scenes)

    # 通过 AIService 实例的 _pick_prompt 模拟轮换（本地模式，不发网络请求）
    ai = ai_service.AIService()
    all_ok = True
    summary = {}
    for scene, plist in prompts.items():
        l1 = sum(1 for p in plist if p[1] == 1)
        l2 = sum(1 for p in plist if p[1] == 2)
        l3 = sum(1 for p in plist if p[1] == 3)
        struct_ok = (len(plist) == 8 and l1 >= 5 and l2 >= 2 and l3 >= 1)
        history = []
        seq = []
        for i in range(12):
            q = ai._pick_prompt(scene, 1, history)
            seq.append(q)
            history.append({"user": f"answer {i}", "ai": q})
        first8 = seq[:8]
        distinct8 = len(set(first8)) == 8
        consecutive = sum(1 for a, b in zip(seq, seq[1:]) if a == b)
        ok = struct_ok and distinct8 and consecutive == 0
        all_ok = all_ok and ok
        summary[scene] = {"total": len(plist), "L1": l1, "L2": l2, "L3": l3,
                          "first8_distinct": len(set(first8)),
                          "consecutive_repeats": consecutive, "ok": ok}
        check(f"K05-{scene}", f"场景 {scene} 模板结构+轮换", ok, summary[scene])

    # 开场的纯开场白也算入历史：模拟 dialogue_service 历史格式（含 user="" 开场）
    history = [{"user": "", "ai": ai._pick_prompt("Greeting", 1, [])}]
    q1 = ai._pick_prompt("Greeting", 1, history)
    check("K05-OPEN", "开场白后的第一句不与开场白重复", q1 != history[0]["ai"],
          f"open={history[0]['ai']!r} next={q1!r}")

    # _local_reply 端到端：带纠错
    r = ai._local_reply("Daily Life", 1, [], "She drinking milk")
    ok = r.get("reply_en") and r.get("correction") == "She is drinking milk." \
        and r.get("used_llm") is False
    check("K05-K06-REPLY", "_local_reply 复用本地纠错且结构不变", ok,
          {k: r.get(k) for k in ("reply_en", "correction", "used_llm")})
    print(f"  K-05 场景全部通过={all_ok}")


def main():
    print("=" * 70)
    print("English Agent V1.0.1 单元回归（K-05 / K-06 / K-07）")
    print("时间:", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("=" * 70)
    print("\n--- K-07 规则评分 ---")
    test_k07()
    print("\n--- K-06 本地纠错 ---")
    test_k06()
    print("\n--- K-05 口语模板 ---")
    test_k05()

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["ok"])
    print("\n" + "=" * 70)
    print(f"合计：{passed}/{total} 通过，{total - passed} 失败")
    out_dir = os.path.join(ROOT, "tests", "results")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "unit_rules_v101.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"time": datetime.now().isoformat(timespec="seconds"),
                   "passed": passed, "total": total, "cases": RESULTS},
                  f, ensure_ascii=False, indent=2)
    print("结果已写入:", out)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()