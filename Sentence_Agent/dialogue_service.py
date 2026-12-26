# -*- coding: utf-8 -*-
"""
口语陪练处理逻辑
==============
- 8 个对话场景
- 难度管理（Level 1-5）
- 对话流程：AI 提问 → 用户回答 → 纠错 → 下一问
- 学习记录保存
"""

import json
import re

import database as db
from ai_service import AIService, usage
from voice_service import tts, asr

SCENES = ["Greeting", "Airport", "Hotel", "Restaurant",
          "Shopping", "Daily Life", "Work", "Travel"]

SCENE_ZH = {
    "Greeting": "日常问候", "Airport": "机场交流", "Hotel": "酒店入住",
    "Restaurant": "餐厅点餐", "Shopping": "购物", "Daily Life": "日常生活",
    "Work": "工作交流", "Travel": "旅行交流",
}

ai = AIService()


def get_scenes():
    return [{"key": k, "zh": SCENE_ZH[k]} for k in SCENES]


def build_vocab_hint(scene):
    """根据场景，从知识库抽取相关已学词汇作为提示。"""
    kb = _get_kb()
    chapter_map = {
        "Hotel": "办理酒店入住",
        "Restaurant": "表达对食物的看法",
        "Shopping": "表达对食物的看法",
        "Airport": "观光交通用餐",
        "Travel": "观光交通用餐",
    }
    chapter = chapter_map.get(scene, "")
    words = []
    if chapter and kb:
        words = [w["english"] for w in kb.vocabulary if w.get("chapter") == chapter][:15]
    return ", ".join(words) if words else ""


_kb = None


def _get_kb():
    global _kb
    if _kb is None:
        from knowledge_base import KnowledgeBase
        _kb = KnowledgeBase()
    return _kb


# ---------------------------------------------------------------------------
# 难度管理
# ---------------------------------------------------------------------------
def adjust_level(current, suggested, user_signals):
    """
    根据 AI 建议 + 用户信号调整难度。
    不因偶尔答对就立即升级；需要稳定表现。
    user_signals: {"correct_streak": int, "not_understood": bool, "short_answers": int}
    """
    new_level = current
    streak = user_signals.get("correct_streak", 0)
    not_understood = user_signals.get("not_understood", False)
    short = user_signals.get("short_answers", 0)

    # 连续答对 3 次以上才考虑升级（避免偶尔答对就升级）
    if streak >= 3:
        new_level = min(5, current + 1)
    # 听不懂则立即降级
    elif not_understood and current > 1:
        new_level = max(1, current - 1)
    # 回答过于简短（多次只回一个词）说明吃力
    elif short >= 3 and current > 1:
        new_level = max(1, current - 1)

    # 结合 AI 建议（但 AI 建议不作为唯一依据）
    if suggested and 1 <= suggested <= 5:
        # AI 建议升级需 streak 也够；AI 建议降级则直接采纳
        if suggested < current:
            new_level = suggested
        elif suggested > current and streak >= 3:
            new_level = suggested

    return new_level


# ---------------------------------------------------------------------------
# 对话流程
# ---------------------------------------------------------------------------
def start_dialogue(scene, level=1):
    """开始一段对话，返回开场白。"""
    vocab_hint = build_vocab_hint(scene)
    session_id = db.create_session(scene, level)
    # 开场白
    result = ai.chat(scene, level, [], "（请开始对话，用一句简单的英语和我打招呼/提问）", vocab_hint)
    opening = result["reply_en"] or f"Hello! Welcome to {scene}. How are you?"
    # 记录开场白为第一个 turn（user_text 为空），保证轮换与历史正确
    db.add_turn(session_id, 1, opening, "", opening, "", "",
                result.get("new_words", []), 0, level)
    return {
        "session_id": session_id,
        "scene": scene,
        "level": level,
        "ai_question": opening,
        "new_words": result.get("new_words", []),
        "used_llm": result.get("used_llm", False),
    }


def send_message(session_id, user_text, signals=None):
    """
    用户发言 → AI 理解 → 纠错 → 生成回复。
    signals: 用户信号（是否听不懂等）
    """
    session = db.get_session(session_id)
    if not session:
        return {"error": "会话不存在，请重新开始对话"}

    user_text = (user_text or "").strip()
    if not user_text:
        return {"error": "请输入内容后再发送"}

    scene = session["scene"]
    level = session["level"]
    signals = dict(signals) if isinstance(signals, dict) else {}

    # 检测用户是否表示听不懂
    not_understood = _is_not_understood(user_text)

    # 构建历史（AI 说的话取 ai_reply；开场白那轮的 ai_reply 就是开场白）
    turns = session.get("turns", [])
    history = []
    for t in turns:
        user_said = (t["user_text"] or "").strip()
        ai_said = (t["ai_reply"] or t["ai_question"] or "").strip()
        if user_said:
            history.append({"user": user_said, "ai": ai_said})
        elif ai_said:
            # 开场白（无用户发言）作为 AI 已说过的话加入，用于去重与上下文
            history.append({"user": "", "ai": ai_said})

    vocab_hint = build_vocab_hint(scene)
    result = ai.chat(scene, level, history, user_text, vocab_hint)

    reply_en = result.get("reply_en", "")
    correction = result.get("correction", "")
    correction_zh = result.get("correction_zh", "")
    new_words = result.get("new_words", [])

    # 难度调整
    suggested = result.get("suggested_level", level)
    signals["not_understood"] = not_understood
    new_level = adjust_level(level, suggested, signals)

    # 记录本轮
    seq = len(turns) + 1
    error_notes = ""
    if correction:
        error_notes = correction_zh
    last_ai = (turns[-1]["ai_reply"] or turns[-1]["ai_question"]) if turns else ""
    db.add_turn(session_id, seq, last_ai,
                user_text, reply_en, correction, error_notes, new_words,
                not_understood, new_level)

    # 若有纠错，同步薄弱点
    if correction:
        db.add_weak_point(_extract_point(correction_zh or correction), scene)

    # 更新会话难度
    _update_session_level(session_id, new_level)

    return {
        "ai_reply": reply_en,
        "correction": correction,
        "correction_zh": correction_zh,
        "new_words": new_words,
        "level": new_level,
        "level_changed": new_level != level,
        "not_understood": not_understood,
        "used_llm": result.get("used_llm", False),
    }


def _is_not_understood(text):
    t = text.lower().strip()
    keywords = ["听不懂", "不明白", "don't understand", "dont understand",
                "what do you mean", "pardon", "再说一遍", "repeat", "慢一点",
                "too fast", "太慢", "slow down", "什么意思"]
    return any(k in t for k in keywords)


_POINT_RULES = [
    (("be 动词",), "be 动词"),
    (("doesn't", "第三人称", "主谓一致", "动词原形"), "主谓一致"),
    (("不可数", "a few", "a little"), "可数/不可数"),
    (("want",), "want 用法"),
    (("let",), "let 用法"),
    (("过去式", "yesterday", "过去时间"), "时态"),
    (("home", "arrive", "介词"), "介词"),
    (("very much", "very 修饰"), "副词语序"),
    (("agree",), "动词形式"),
]


def _extract_point(text):
    """把纠错说明映射成简短的语法点标签（供学习教练薄弱点统计）。"""
    if not text:
        return "表达"
    for keywords, label in _POINT_RULES:
        if any(k in text for k in keywords):
            return label
    return "表达"


def _update_session_level(session_id, level):
    db.update_session_level(session_id, level)


def end_dialogue(session_id):
    """结束对话，生成本次学习报告。"""
    session = db.get_session(session_id)
    if not session:
        return {"error": "会话不存在"}

    turns = session.get("turns", [])
    corrections = [t for t in turns if t["correction"]]
    not_understood = [t for t in turns if t["not_understood"]]
    all_new_words = []
    for t in turns:
        try:
            all_new_words.extend(json.loads(t["new_words"] or "[]"))
        except Exception:
            pass
    all_new_words = list(dict.fromkeys(all_new_words))

    # 生成学习建议
    suggestion = _build_suggestion(scene=session["scene"], level=session["level"],
                                   corrections=corrections,
                                   new_words=all_new_words,
                                   not_understood_count=len(not_understood))
    db.end_session(session_id, suggestion)

    return {
        "session_id": session_id,
        "scene": session["scene"],
        "level": session["level"],
        "total_turns": len(turns),
        "correction_count": len(corrections),
        "not_understood_count": len(not_understood),
        "new_words": all_new_words,
        "corrections": [{"wrong_context": t["user_text"], "correction": t["correction"],
                         "note": t["error_notes"]} for t in corrections],
        "suggestion": suggestion,
    }


def _build_suggestion(scene, level, corrections, new_words, not_understood_count):
    parts = []
    parts.append(f"本次「{SCENE_ZH.get(scene, scene)}」场景共练习 {len(corrections)} 处需要改进的地方。")
    if corrections:
        top = corrections[0]
        parts.append(f"重点复习：{top['correction']}")
    if not_understood_count:
        parts.append(f"有 {not_understood_count} 次没听懂，建议下次把语速放慢，多听几遍。")
    if new_words:
        parts.append(f"新词：{', '.join(new_words[:8])}")
    parts.append(f"当前难度 Level {level}，坚持每天练习即可逐步提升。")
    return "；".join(parts)


# ---------------------------------------------------------------------------
# 语音合成
# ---------------------------------------------------------------------------
def synth(text, rate=170):
    """合成语音，返回 base64 音频。"""
    b64, err = tts.synthesize_to_base64(text, rate)
    if b64 is None:
        return {"error": err or "语音合成失败"}
    return {"audio": b64}


def asr_status():
    return {"available": asr.available(), "note": "语音识别暂未接入，请用文字输入。"}


def get_api_usage():
    return usage.summary()
