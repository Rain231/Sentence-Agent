# -*- coding: utf-8 -*-
"""
Learning Coach 统一学习数据汇总层
==================================
复用现有 SQLite 数据库（不新建独立知识库），把四个训练模块的真实记录
汇总成统一视图。所有数据来自真实训练记录，不做主观臆测。

数据来源：
- practice_records   — 造句训练（含中文造句/单词造句/翻译/语法）
- error_bank         — 错题库
- dialogue_sessions  — 口语陪练会话
- dialogue_turns     — 口语陪练明细
- weak_points        — 薄弱知识点同步

注意：当前系统只有「造句训练」和「口语陪练」两个训练模块，
「听力训练」尚无记录表，因此听力能力会如实标记为「样本不足」。
"""

import json
from datetime import datetime, timedelta

import database as db

# 样本不足阈值：某能力相关记录数低于此值则标记样本不足
MIN_SAMPLE = 3


# ---------------------------------------------------------------------------
# 1. 全量数据汇总
# ---------------------------------------------------------------------------
def summary():
    """汇总所有模块的数据概览（供首页与顾问使用）。"""
    stats = db.get_stats()          # 造句训练统计
    d_stats = db.get_dialogue_stats()  # 口语陪练统计
    return {
        "sentence": {
            "total": stats["total"],
            "correct": stats["correct"],
            "wrong": stats["wrong"],
            "accuracy": stats["accuracy"],
            "error_bank_count": stats["error_bank_count"],
            "error_type_dist": stats["error_type_dist"],
        },
        "dialogue": d_stats,
        "weak_points": db.get_weak_points(20),
        "kb": _kb_stats(),
    }


def _kb_stats():
    """知识库规模（不含掌握状态，仅规模）。"""
    from knowledge_base import KnowledgeBase
    kb = KnowledgeBase()
    return kb.stats()


# ---------------------------------------------------------------------------
# 2. 按日期范围取记录（供每周报告、趋势分析）
# ---------------------------------------------------------------------------
def _practice_records_since(days):
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM practice_records WHERE date >= ? ORDER BY id", (cutoff,)
        ).fetchall()
    return [dict(r) for r in rows]


def _dialogue_sessions_since(days):
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM dialogue_sessions WHERE date >= ? ORDER BY id", (cutoff,)
        ).fetchall()
    return [dict(r) for r in rows]


def _dialogue_turns_since(days):
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT t.* FROM dialogue_turns t JOIN dialogue_sessions s ON t.session_id=s.id "
            "WHERE s.date >= ? ORDER BY t.id", (cutoff,)
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 3. 四项能力评估
# ---------------------------------------------------------------------------
def assess_abilities():
    """评估四项能力。数据不足返回 sample_insufficient=True，不给分数。"""
    return {
        "vocabulary": _assess_vocabulary(),
        "sentence": _assess_sentence(),
        "speaking": _assess_speaking(),
        "listening": _assess_listening(),
    }


def _assess_vocabulary():
    """词汇能力：认识多少、主动使用多少、易忘词。"""
    kb_records = _practice_records_since(9999)
    word_records = [r for r in kb_records if r["mode"] == "word"]

    # 主动使用：word 模式下独立答对（造出正确句子）
    used = [r for r in word_records if r["is_correct"] == 1 and r["independent"] == 1]
    # 易忘词：word 模式下答错
    forgotten = [r for r in word_records if r["is_correct"] == 0]

    from knowledge_base import KnowledgeBase
    kb = KnowledgeBase()
    total_words = len(kb.vocabulary)

    sample = len(word_records)
    result = {
        "total_words": total_words,       # 知识库收录单词数
        "active_used": len(set(r["question"] for r in used)),  # 主动正确使用过的单词数
        "forget_prone": _top_by_key(forgotten, "question", 5),  # 易忘单词
        "sample_count": sample,
    }
    result["sample_insufficient"] = sample < MIN_SAMPLE
    if sample >= MIN_SAMPLE:
        result["active_rate"] = round(len(used) / sample * 100, 1)
    return result


def _assess_sentence():
    """造句能力：独立造句正确率、语法错误频率、复杂句表达。"""
    recs = _practice_records_since(9999)
    sentence_recs = [r for r in recs if r["mode"] in ("sentence", "translation")]

    total = len(sentence_recs)
    correct = sum(1 for r in sentence_recs if r["is_correct"] == 1)
    independent = [r for r in sentence_recs if r["independent"] == 1]
    indep_correct = sum(1 for r in independent if r["is_correct"] == 1)

    # 语法错误频率：所有记录中 error_types 非空的比例
    err_recs = [r for r in recs if r["error_types"] and r["error_types"] != "[]"]
    error_freq = round(len(err_recs) / len(recs) * 100, 1) if recs else 0

    # 复杂句表达：answer 长度 > 30 字符且正确的比例
    long_correct = [r for r in sentence_recs
                    if r["is_correct"] == 1 and r["user_answer"] and len(r["user_answer"]) > 30]

    result = {
        "sample_count": total,
        "accuracy": round(correct / total * 100, 1) if total else 0,
        "independent_accuracy": round(indep_correct / len(independent) * 100, 1) if independent else 0,
        "error_freq": error_freq,
        "complex_rate": round(len(long_correct) / total * 100, 1) if total else 0,
        "top_error_types": _error_type_dist(recs),
    }
    result["sample_insufficient"] = total < MIN_SAMPLE
    return result


def _assess_speaking():
    """口语能力：独立程度、平均表达长度、语法错误频率、对话完成情况。"""
    sessions = _dialogue_sessions_since(9999)
    turns = _dialogue_turns_since(9999)

    # 用户发言的 turn（排除开场白 user_text 为空）
    user_turns = [t for t in turns if t["user_text"] and t["user_text"].strip()]
    # 平均表达长度（按词数）
    lengths = [len(t["user_text"].split()) for t in user_turns]
    avg_len = round(sum(lengths) / len(lengths), 1) if lengths else 0

    # 语法错误频率：有 correction 的比例
    corrected = [t for t in user_turns if t["correction"] and t["correction"].strip()]
    error_freq = round(len(corrected) / len(user_turns) * 100, 1) if user_turns else 0

    # 独立程度：无 correction 且无 not_understood 的比例（近似"顺利独立表达"）
    smooth = [t for t in user_turns
              if (not t["correction"] or not t["correction"].strip()) and t["not_understood"] == 0]
    independence = round(len(smooth) / len(user_turns) * 100, 1) if user_turns else 0

    # 对话完成情况：已结束会话比例
    ended = [s for s in sessions if s["ended"] == 1]
    completion = round(len(ended) / len(sessions) * 100, 1) if sessions else 0

    result = {
        "session_count": len(sessions),
        "turn_count": len(user_turns),
        "avg_len": avg_len,
        "error_freq": error_freq,
        "independence": independence,
        "completion": completion,
        "not_understood_count": sum(1 for t in user_turns if t["not_understood"] == 1),
    }
    result["sample_insufficient"] = len(user_turns) < MIN_SAMPLE
    return result


def _assess_listening():
    """听力能力（Listening Agent V1.0）：读取 listening_records 的听写成绩。

    口径：accuracy = 所有听写记录的平均得分（0-100，按原文词命中率计）；
    0 条记录时保持与原实现完全一致的返回（样本不足，不虚构数据）。
    """
    with db.connection() as conn:
        row = conn.execute("""
            SELECT COUNT(*) c,
                   AVG(score) avg_score,
                   COALESCE(SUM(is_perfect=1), 0) perfect,
                   COALESCE(SUM(missing_count), 0) missing,
                   COALESCE(SUM(wrong_count), 0) wrong,
                   COALESCE(SUM(spelling_count), 0) spelling,
                   COALESCE(SUM(extra_count), 0) extra
            FROM listening_records
        """).fetchone()
    total = row["c"]
    if not total:
        return {
            "sample_insufficient": True,
            "note": "尚未开展听力训练，暂无听写数据。",
            "sample_count": 0,
        }
    avg_score = round(row["avg_score"], 1) if row["avg_score"] is not None else 0
    perfect = row["perfect"] or 0
    result = {
        "sample_count": total,
        "accuracy": avg_score,
        "perfect_count": perfect,
        "perfect_rate": round(perfect / total * 100, 1),
        "mistake_counts": {
            "missing": row["missing"] or 0,
            "wrong": row["wrong"] or 0,
            "spelling": row["spelling"] or 0,
            "extra": row["extra"] or 0,
        },
        "note": f"已完成 {total} 次听写，平均得分 {avg_score} 分（满分 100），全对 {perfect} 次。",
    }
    result["sample_insufficient"] = total < MIN_SAMPLE
    return result


# ---------------------------------------------------------------------------
# 辅助：错误类型分布、按 key 统计 top
# ---------------------------------------------------------------------------
def _error_type_dist(recs):
    dist = {}
    for r in recs:
        if not r["error_types"] or r["error_types"] == "[]":
            continue
        try:
            for t in json.loads(r["error_types"]):
                dist[t] = dist.get(t, 0) + 1
        except Exception:
            pass
    return dict(sorted(dist.items(), key=lambda x: -x[1]))


def _top_by_key(recs, key, n):
    counter = {}
    for r in recs:
        k = r.get(key, "")
        if k:
            counter[k] = counter.get(k, 0) + 1
    return [{"item": k, "count": v}
            for k, v in sorted(counter.items(), key=lambda x: -x[1])[:n]]


if __name__ == "__main__":
    import pprint
    print("=== 数据汇总 ===")
    pprint.pprint(summary())
    print("\n=== 四项能力评估 ===")
    pprint.pprint(assess_abilities())
