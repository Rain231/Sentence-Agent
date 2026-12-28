# -*- coding: utf-8 -*-
"""
Learning Coach 核心服务
=======================
- 每日学习计划（默认 20 分钟，按薄弱点动态调整，可追溯原因）
- 智能复习队列（优先多次答错/反复语法错误/听不懂/不会表达的内容）
- 动态难度调整
- 每周学习报告
- AI 学习顾问（基于真实记录，本地规则引擎，可选 DeepSeek 增强）

所有结论均来自 coach_data 的真实训练记录，不做主观臆测。
"""

import json
import random
from datetime import datetime, timedelta

import database as db
import coach_data as cd


# ---------------------------------------------------------------------------
# 1. 每日学习计划
# ---------------------------------------------------------------------------
DEFAULT_MINUTES = 20
BASE_ALLOC = {"vocabulary": 5, "sentence": 5, "speaking": 5, "listening": 5}


def build_daily_plan(custom_minutes=None):
    """生成今日学习计划，返回分配 + 每项理由。"""
    minutes = custom_minutes or DEFAULT_MINUTES
    abilities = cd.assess_abilities()
    reasons = _analyze_weakness(abilities)

    alloc = dict(BASE_ALLOC)

    # 动态调整：有真实数据的薄弱项 +2 分钟，最强项 -2 分钟（总量守恒）
    w = reasons["weakest"]
    if w:
        alloc[w] = alloc.get(w, 5) + 2
        strongest = reasons["strongest"]
        if strongest and strongest != w:
            alloc[strongest] = max(3, alloc.get(strongest, 5) - 2)

    # 样本不足的能力：保持基础训练时间不变（仍需练习补数据），不额外扣减

    # 若用户自定义了总时长，按比例缩放各模块分钟数
    if custom_minutes and custom_minutes != DEFAULT_MINUTES:
        base_total = DEFAULT_MINUTES
        alloc = {k: round(v * custom_minutes / base_total) for k, v in alloc.items()}
        # 修正四舍五入导致的总量偏差
        diff = custom_minutes - sum(alloc.values())
        if diff != 0:
            first_key = next(iter(alloc))
            alloc[first_key] += diff

    tasks = _build_tasks(abilities, alloc, reasons)

    return {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "total_minutes": sum(alloc.values()),
        "allocation": alloc,
        "reasons": reasons,
        "tasks": tasks,
        "traceable": True,
    }


def _analyze_weakness(abilities):
    """分析当前最薄弱/最强能力，输出可追溯理由。

    注意：样本不足的能力不参与「最弱/最强」排序（它没有数据证明自己弱），
    单独在 reasons 里提示，避免把「没练过」误判成「最薄弱」。
    """
    scores = {}
    notes = {}
    insufficient = []

    # 词汇：主动使用率越低越弱
    v = abilities["vocabulary"]
    if v["sample_insufficient"]:
        insufficient.append(("vocabulary", "尚无足够词汇训练记录"))
    else:
        scores["vocabulary"] = v.get("active_rate", 0)
        notes["vocabulary"] = f"主动使用率 {v['active_rate']}%，易忘词 {len(v['forget_prone'])} 个"

    # 造句：正确率
    s = abilities["sentence"]
    if s["sample_insufficient"]:
        insufficient.append(("sentence", "尚无足够造句记录"))
    else:
        scores["sentence"] = s["accuracy"]
        notes["sentence"] = f"独立造句正确率 {s['accuracy']}%，语法错误频率 {s['error_freq']}%"

    # 口语：独立性
    sp = abilities["speaking"]
    if sp["sample_insufficient"]:
        insufficient.append(("speaking", "尚无足够口语记录"))
    else:
        scores["speaking"] = sp["independence"]
        notes["speaking"] = f"独立表达率 {sp['independence']}%，平均句长 {sp['avg_len']} 词"

    # 听力：样本不足单独提示，不参与排序
    if abilities["listening"]["sample_insufficient"]:
        insufficient.append(("listening", "尚未开展听力训练"))
    else:
        scores["listening"] = abilities["listening"].get("accuracy", 0)
        notes["listening"] = f"听力正确率 {abilities['listening'].get('accuracy', 0)}%"

    # 为样本不足项补理由文字
    for key, msg in insufficient:
        notes[key] = msg

    if not scores:
        # 全部样本不足：无法判断真实最弱，默认均衡
        return {
            "weakest": None,
            "strongest": None,
            "reasons": notes,
            "notes": notes,
            "insufficient": insufficient,
        }

    weakest = min(scores, key=scores.get)
    strongest = max(scores, key=scores.get)
    return {
        "weakest": weakest,
        "strongest": strongest,
        "reasons": notes,
        "notes": notes,
        "insufficient": insufficient,
    }


def _build_tasks(abilities, alloc, reasons):
    """生成每项的具体任务清单。"""
    tasks = []
    for key in ["vocabulary", "sentence", "speaking", "listening"]:
        mins = alloc[key]
        tasks.append({
            "key": key,
            "name": _KEY_NAME[key],
            "minutes": mins,
            "action": _KEY_ACTION[key],
            "focus": _focus_for(key, abilities, reasons),
        })
    return tasks


_KEY_NAME = {
    "vocabulary": "词汇复习",
    "sentence": "中文提示造句",
    "speaking": "AI口语交流",
    "listening": "听力训练",
}
_KEY_ACTION = {
    "vocabulary": "打开造句训练 → 单词造句，用抽到的单词造一个句子",
    "sentence": "打开造句训练 → 今日训练，完成中文提示造句",
    "speaking": "打开口语陪练 → 选一个场景开始对话",
    "listening": "打开听力训练，听音频并输入你听到的句子",
}


def _focus_for(key, abilities, reasons):
    """给出每项的针对性提示。"""
    if key == "vocabulary":
        forget = abilities["vocabulary"]["forget_prone"]
        if forget:
            return "重点复习：" + "、".join(f["item"] for f in forget[:3])
        return "优先复习错题库中的单词"
    if key == "sentence":
        errs = abilities["sentence"]["top_error_types"]
        if errs:
            return "重点语法：" + "、".join(list(errs)[:3])
        return "注意主谓一致和时态"
    if key == "speaking":
        return "尝试连续说 2-3 句，减少中文依赖"
    if key == "listening":
        return "先听常速，再按需慢速重听；重点留意弱读、连读和重音"
    return ""


# ---------------------------------------------------------------------------
# 2. 智能复习队列
# ---------------------------------------------------------------------------
def build_review_queue():
    """建立复习队列：多次答错的单词、反复语法错误、听不懂、不会表达的内容。"""
    items = []

    # 2.1 错题库中多次出现的题目（按出现次数排序）
    with db.connection() as conn:
        rows = conn.execute("""
            SELECT question, reference, COUNT(*) c, MAX(date) last_date
            FROM error_bank WHERE mastered=0 GROUP BY question
            HAVING c >= 1 ORDER BY c DESC, last_date DESC LIMIT 15
        """).fetchall()
    for r in rows:
        items.append({
            "type": "错题",
            "content": r["question"],
            "reference": r["reference"],
            "count": r["c"],
            "reason": f"答错 {r['c']} 次",
            "hint": "先回忆，再作答（不直接看答案）",
        })

    # 2.2 反复出现的语法错误
    err_dist = _error_type_distribution()
    for etype, cnt in list(err_dist.items())[:5]:
        items.append({
            "type": "语法",
            "content": etype,
            "reference": "",
            "count": cnt,
            "reason": f"出现 {cnt} 次语法错误",
            "hint": "做一次针对该语法点的专项造句",
        })

    # 2.3 听不懂的句子（口语）
    with db.connection() as conn:
        rows = conn.execute("""
            SELECT ai_question FROM dialogue_turns WHERE not_understood=1
            ORDER BY id DESC LIMIT 10
        """).fetchall()
    for r in rows:
        items.append({
            "type": "听不懂",
            "content": r["ai_question"],
            "reference": "",
            "count": 1,
            "reason": "口语对话中表示听不懂",
            "hint": "重新听一遍（或看文字），尝试复述",
        })

    # 2.4 薄弱知识点
    for w in db.get_weak_points(10):
        items.append({
            "type": "薄弱点",
            "content": w["point"],
            "reference": "",
            "count": w["count"],
            "reason": f"同步 {w['count']} 次",
            "hint": "尝试主动使用这个表达",
        })

    # 2.5 听力听写错题（Listening Agent V1.0 接入；只列待复习，答对后自动移出）
    _LISTEN_MISTAKE_ZH = {
        "spelling": "拼写错误（规则判断）",
        "wrong": "疑似听错（启发式判断）",
        "missing": "漏写",
        "extra": "多写",
    }
    for m in db.get_listening_mistakes(10, only_pending=True):
        types = m.get("mistake_types") or []
        type_zh = "、".join(_LISTEN_MISTAKE_ZH.get(t, t) for t in types)
        items.append({
            "type": "听力",
            "content": m["ref_text"],
            "reference": "",
            "count": m.get("review_count", 0) or 1,
            "reason": "听写答错：" + (type_zh or "有错误"),
            "hint": "到「听力训练」用慢速再听一遍，再选「错题复习」重做（不是语音识别评分）",
        })

    return {"total": len(items), "items": items}


def _error_type_distribution():
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT error_types FROM practice_records WHERE error_types != '[]'"
        ).fetchall()
    dist = {}
    for r in rows:
        try:
            for t in json.loads(r["error_types"]):
                dist[t] = dist.get(t, 0) + 1
        except Exception:
            pass
    return dict(sorted(dist.items(), key=lambda x: -x[1]))


# ---------------------------------------------------------------------------
# 3. 动态难度调整
# ---------------------------------------------------------------------------
def suggest_level():
    """根据最近表现建议难度等级（1-5）。"""
    s = cd.assess_abilities()["sentence"]
    sp = cd.assess_abilities()["speaking"]

    # 优先看造句正确率
    if not s["sample_insufficient"]:
        acc = s["accuracy"]
        if acc >= 90:
            return 4
        if acc >= 75:
            return 3
        if acc >= 50:
            return 2
        return 1

    # 造句样本不足时看口语独立性
    if not sp["sample_insufficient"]:
        if sp["independence"] >= 90:
            return 3
        if sp["independence"] >= 70:
            return 2
        return 1

    return 2  # 都样本不足，默认中等偏易


# ---------------------------------------------------------------------------
# 4. 每周学习报告
# ---------------------------------------------------------------------------
def weekly_report():
    """生成本周报告，与上周对比。"""
    now = datetime.now()
    this_week = _report_for_range(0, 6)
    last_week = _report_for_range(7, 13)

    # 高频错误
    err_dist = _error_type_distribution()

    # 下周重点
    abilities = cd.assess_abilities()
    reasons = _analyze_weakness(abilities)
    next_focus = reasons["weakest"] or "全面均衡"

    return {
        "week": now.strftime("%Y-%m-%d"),
        "this_week": this_week,
        "last_week": last_week,
        "comparison": _compare(this_week, last_week),
        "top_errors": list(err_dist.items())[:5],
        "next_focus": next_focus,
        "note": "训练次数增加 ≠ 能力提升；请结合正确率变化判断真实进步。",
    }


def _report_for_range(start_days_ago, end_days_ago):
    """统计 [end_days_ago, start_days_ago] 天前的数据。"""
    start = datetime.now() - timedelta(days=start_days_ago)
    end = datetime.now() - timedelta(days=end_days_ago)
    start_str = start.strftime("%Y-%m-%d")
    end_str = end.strftime("%Y-%m-%d")

    with db.connection() as conn:
        # 造句
        total = conn.execute(
            "SELECT COUNT(*) c FROM practice_records WHERE date(date) BETWEEN date(?) AND date(?)",
            (end_str, start_str)).fetchone()["c"]
        correct = conn.execute(
            "SELECT COUNT(*) c FROM practice_records WHERE is_correct=1 "
            "AND date(date) BETWEEN date(?) AND date(?)",
            (end_str, start_str)).fetchone()["c"]
        # 口语
        sessions = conn.execute(
            "SELECT COUNT(*) c FROM dialogue_sessions WHERE ended=1 "
            "AND date(date) BETWEEN date(?) AND date(?)",
            (end_str, start_str)).fetchone()["c"]
        turns = conn.execute(
            "SELECT COUNT(*) c FROM dialogue_turns t JOIN dialogue_sessions s ON t.session_id=s.id "
            "WHERE s.ended=1 AND date(s.date) BETWEEN date(?) AND date(?)",
            (end_str, start_str)).fetchone()["c"]

    return {
        "practice_count": total,
        "accuracy": round(correct / total * 100, 1) if total else 0,
        "dialogue_sessions": sessions,
        "dialogue_turns": turns,
        # 学习时长估算：造句每题约 1 分钟，口语每轮约 0.5 分钟
        "estimated_minutes": round(total * 1 + turns * 0.5),
    }


def _compare(this, last):
    """对比本周与上周。"""
    def delta(cur, prev, key):
        if prev[key] == 0:
            return "新增" if cur[key] > 0 else "持平"
        pct = (cur[key] - prev[key]) / prev[key] * 100
        return f"{'+' if pct > 0 else ''}{round(pct)}%"

    return {
        "practice_count": delta(this, last, "practice_count"),
        "accuracy": delta(this, last, "accuracy"),
        "dialogue_sessions": delta(this, last, "dialogue_sessions"),
        "estimated_minutes": delta(this, last, "estimated_minutes"),
    }


# ---------------------------------------------------------------------------
# 5. AI 学习顾问（基于真实记录，本地规则，可选 DeepSeek）
# ---------------------------------------------------------------------------
def advisor_answer(question):
    """回答学习咨询，全部基于真实记录。"""
    q = question.strip()
    summary = cd.summary()
    abilities = cd.assess_abilities()
    reasons = _analyze_weakness(abilities)

    # 关键词匹配
    if any(k in q for k in ["进步", "进步", "提高", "变化", "怎么样", "如何"]):
        return _answer_progress(summary, abilities)
    if any(k in q for k in ["短板", "弱点", "不足", "薄弱", "最大"]):
        return _answer_weakness(reasons, abilities)
    if any(k in q for k in ["认识单词", "不会造句", "会背", "写不出", "说不出", "造句"]):
        return _answer_word_to_sentence(abilities)
    if any(k in q for k in ["听力", "listen"]):
        return _answer_listening(abilities)
    if any(k in q for k in ["今天", "重点", "学什么", "计划", "每日"]):
        return _answer_today(summary, reasons)
    return _answer_default(summary, reasons)


def _answer_progress(summary, abilities):
    s = summary["sentence"]
    d = summary["dialogue"]
    lines = ["根据你的真实训练记录："]
    lines.append(f"· 造句训练共 {s['total']} 次，正确率 {s['accuracy']}%。")
    lines.append(f"· 口语对话 {d['total_sessions']} 次（{d['total_turns']} 轮），纠正 {d['total_corrections']} 次。")
    if s["total"] == 0 and d["total_sessions"] == 0:
        lines.append("目前训练记录还很少，暂时看不出明显进步趋势。建议先坚持每天 20 分钟训练。")
    elif s["accuracy"] >= 80:
        lines.append("造句正确率较高，说明基础掌握不错，可以尝试更长的句子。")
    elif s["accuracy"] < 50 and s["total"] > 0:
        lines.append("造句正确率偏低，建议放慢节奏，先夯实主谓一致和时态。")
    return "\n".join(lines)


def _answer_weakness(reasons, abilities):
    if not reasons["weakest"]:
        return "目前训练样本不足，还无法准确判断最大短板。建议先完成几次完整训练。"
    w = reasons["weakest"]
    name = _KEY_NAME.get(w, w)
    detail = reasons["reasons"].get(w, "")
    return f"你当前最明显的短板是「{name}」。依据：{detail}。\n建议优先安排这项训练，我会在每日计划里自动增加它的时间。"


def _answer_word_to_sentence(abilities):
    v = abilities["vocabulary"]
    s = abilities["sentence"]
    if v["sample_insufficient"]:
        return ("认识单词却不会造句，通常是因为「认识」停留在被动识别（能看懂/听懂），"
                "而「造句」需要主动调取词汇并组织语法。建议：用「单词造句」功能，"
                "每天把 3-5 个已学单词主动造一个句子，把被动词汇转化为主动词汇。")
    active_rate = v.get("active_rate", 0)
    return (f"你目前主动使用率约 {active_rate}%（知识库 {v['total_words']} 词中，"
            f"主动正确使用过的词有限）。这正说明「认识」和「会用」之间有差距。"
            "破解方法就是主动回忆 + 造句输出，而不是反复看单词表。")


def _answer_listening(abilities):
    l = abilities["listening"]
    if l["sample_insufficient"]:
        return ("你还没有听力训练记录，无法评估听力水平。建议先做听写练习："
                "听 AI 口语回答 → 写下/复述听到的句子 → 对照文字检查漏听词。")
    acc = l.get("accuracy", 0)
    return (f"你已完成 {l.get('sample_count', 0)} 次听写，平均得分 {acc} 分（满分 100），"
            f"全对 {l.get('perfect_count', 0)} 次。错题已自动加入复习队列，"
            "可到「听力训练」用慢速重听并做错题复习。")


def _answer_today(summary, reasons):
    plan = build_daily_plan()
    alloc = plan["allocation"]
    lines = ["今天的建议安排（共 %d 分钟）：" % plan["total_minutes"]]
    for key, mins in alloc.items():
        lines.append(f"· {_KEY_NAME[key]}：{mins} 分钟")
    if reasons["weakest"]:
        lines.append(f"当前薄弱项是「{_KEY_NAME.get(reasons['weakest'])}」，已相应增加时间。")
    return "\n".join(lines)


def _answer_default(summary, reasons):
    return ("我是你的英语学习教练，基于你的真实训练记录回答。你可以问我：\n"
            "· 我最近有什么进步？\n· 我最大的短板是什么？\n· 为什么认识单词却不会造句？\n"
            "· 怎么提高听力？\n· 今天应该重点学什么？")


# ---------------------------------------------------------------------------
# 6. 前端视图封装（统一输出格式）
# ---------------------------------------------------------------------------
def summary_view():
    s = cd.summary()
    return {
        "sentence": s["sentence"],
        "dialogue": s["dialogue"],
        "kb": s["kb"],
        "weak_points": s["weak_points"],
    }


def abilities_view():
    return cd.assess_abilities()


def plan_view(custom_minutes=None):
    return build_daily_plan(custom_minutes)


def review_view():
    return build_review_queue()


def weekly_view():
    return weekly_report()


def _ability_text(key, a):
    """把单项能力评估格式化成一行中文（导出报告用，不输出原始 JSON）。"""
    if key == "vocabulary":
        return (f"主动使用率 {a.get('active_rate', 0)}%"
                f"（主动正确使用 {a.get('active_used', 0)} 词 / 题库 {a.get('total_words', 0)} 词），"
                f"样本 {a.get('sample_count', 0)} 次，易忘词 {len(a.get('forget_prone', []))} 个")
    if key == "sentence":
        top = "、".join(list(a.get("top_error_types", {}).keys())[:3]) or "无"
        return (f"正确率 {a.get('accuracy', 0)}%（样本 {a.get('sample_count', 0)} 题），"
                f"语法错误频率 {a.get('error_freq', 0)}%，高频错误：{top}")
    if key == "speaking":
        return (f"独立表达率 {a.get('independence', 0)}%，平均句长 {a.get('avg_len', 0)} 词，"
                f"对话 {a.get('session_count', 0)} 次 / {a.get('turn_count', 0)} 轮，"
                f"完成率 {a.get('completion', 0)}%")
    if key == "listening":
        return str(a.get("note", "暂无数据"))
    return "—"


def export_report():
    """导出完整学习报告（Markdown 文本，纯文字无原始 JSON）。"""
    summary = cd.summary()
    abilities = cd.assess_abilities()
    weekly = weekly_report()
    review = build_review_queue()

    lines = []
    lines.append("# 英语学习成长报告")
    lines.append(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")
    lines.append("## 一、数据总览")
    lines.append(f"- 造句训练：{summary['sentence']['total']} 次，正确率 {summary['sentence']['accuracy']}%")
    lines.append(f"- 口语对话：{summary['dialogue']['total_sessions']} 次 / {summary['dialogue']['total_turns']} 轮")
    lines.append(f"- 知识库：词汇 {summary['kb']['vocabulary']}、句子 {summary['kb']['sentences']}、语法 {summary['kb']['grammar']}")
    lines.append("")
    lines.append("## 二、四项能力评估")
    for key, name in [("vocabulary", "词汇"), ("sentence", "造句"),
                      ("speaking", "口语"), ("listening", "听力")]:
        a = abilities[key]
        if a.get("sample_insufficient"):
            lines.append(f"- {name}：样本不足（{a.get('note', '记录太少，暂不评估')}）")
        else:
            lines.append(f"- {name}：{_ability_text(key, a)}")
    lines.append("")
    lines.append("## 三、本周报告")
    tw = weekly["this_week"]
    lines.append(f"- 完成题目：{tw['practice_count']} 题")
    lines.append(f"- 造句正确率：{tw['accuracy']}%")
    lines.append(f"- 口语训练：{tw['dialogue_sessions']} 次（{tw['dialogue_turns']} 轮）")
    lines.append(f"- 估算练习时长：{tw['estimated_minutes']} 分钟（按造句每题约 1 分钟、口语每轮约 0.5 分钟估算）")
    cmp = weekly["comparison"]
    lines.append("周环比：" + "｜".join([
        f"完成题目 {cmp['practice_count']}",
        f"正确率 {cmp['accuracy']}",
        f"口语次数 {cmp['dialogue_sessions']}",
        f"估算时长 {cmp['estimated_minutes']}",
    ]))
    if weekly.get("top_errors"):
        lines.append("高频错误：" + "、".join(f"{t}（{c} 次）" for t, c in weekly["top_errors"]))
    lines.append("")
    lines.append("## 四、待复习")
    if not review["items"]:
        lines.append("- 暂无待复习内容")
    for it in review["items"][:10]:
        lines.append(f"- [{it['type']}] {it['content']}（{it['reason']}）")
    lines.append("")
    lines.append("## 五、下周重点")
    focus = weekly["next_focus"]
    lines.append(_KEY_NAME.get(focus, str(focus)))
    lines.append("")
    lines.append("> 说明：训练次数增加 ≠ 能力提升，请结合正确率变化判断真实进步。")
    return "\n".join(lines)


if __name__ == "__main__":
    import pprint
    print("=== 每日计划 ===")
    pprint.pprint(build_daily_plan())
    print("\n=== 复习队列 ===")
    pprint.pprint(build_review_queue())
    print("\n=== 建议难度 ===")
    print(suggest_level())
    print("\n=== 每周报告 ===")
    pprint.pprint(weekly_report())
