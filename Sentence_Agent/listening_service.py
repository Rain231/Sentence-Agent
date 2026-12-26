"""Listening Agent V1.0 —— 听力听写（打字听写，不接入 ASR）核心服务。

设计要点（与 docs/LISTENING_AGENT_DESIGN.md 一致）：
- 题库：English_Agent/data/listening.json（首期 30 句，弱读 / 连读 / 重音各 10 句）
- 音频：macOS `say` + `afconvert` 生成 wav，内容寻址缓存到 audio/listening/
- 比对：文本规则比对（归一化 + 词级 Levenshtein 对齐），五类标签严格区分为：
    ok        正确
    spelling  拼写错误（规则判断）
    wrong     疑似听错（启发式判断）—— 只依据字母/读音骨架的启发式规则，不是语音识别
    missing   漏写
    extra     多写
- 数据：listening_records（成绩）+ listening_mistakes（错题，接入 Coach 复习队列）

本模块不做任何语音识别（ASR）；「疑似听错」只是根据文本差异给出的复习提示。
"""

import json
import os
import random
import re

import database as db
import voice_service

# 五类标签：后端、前端、文档统一使用这一套措辞
TYPE_LABELS = {
    "ok": "正确",
    "spelling": "拼写错误（规则判断）",
    "wrong": "疑似听错（启发式判断）",
    "missing": "漏写",
    "extra": "多写",
}
TYPE_ORDER = ("ok", "spelling", "wrong", "missing", "extra")

FOCUS_VALUES = ("weak_form", "linking", "stress")
FOCUS_ZH = {"weak_form": "弱读", "linking": "连读", "stress": "重音"}
QUIZ_FOCUS_VALUES = ("all", "weak_form", "linking", "stress", "review")
QUIZ_FOCUS_ZH = {"all": "综合", "weak_form": "弱读", "linking": "连读",
                 "stress": "重音", "review": "错题复习"}
RATE_WPM = {"normal": 170, "slow": 120}
SUBMIT_RATES = ("normal", "slow", "mixed")
QUIZ_SIZE = 5
MAX_QUIZ_COUNT = 10

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_DATA_PATH = os.path.join(
    os.path.dirname(_BASE_DIR), "English_Agent", "data", "listening.json")

_cache = {"path": None, "mtime": None, "items": None, "by_id": None}

# ---- 归一化：缩写展开 + 数字归一（1-20/整十与英文词等价） ----
_CONTRACTIONS = {
    "i'm": "i am", "i've": "i have", "i'll": "i will", "i'd": "i would",
    "you're": "you are", "you've": "you have", "you'll": "you will", "you'd": "you would",
    "he's": "he is", "he'll": "he will", "he'd": "he would",
    "she's": "she is", "she'll": "she will", "she'd": "she would",
    "it's": "it is", "it'll": "it will", "it'd": "it would",
    "we're": "we are", "we've": "we have", "we'll": "we will", "we'd": "we would",
    "they're": "they are", "they've": "they have", "they'll": "they will", "they'd": "they would",
    "that's": "that is", "there's": "there is", "here's": "here is", "what's": "what is",
    "who's": "who is", "where's": "where is", "how's": "how is",
    "let's": "let us",
    "don't": "do not", "doesn't": "does not", "didn't": "did not",
    "isn't": "is not", "aren't": "are not", "wasn't": "was not", "weren't": "were not",
    "haven't": "have not", "hasn't": "has not", "hadn't": "had not",
    "can't": "can not", "couldn't": "could not", "won't": "will not",
    "wouldn't": "would not", "shouldn't": "should not", "mustn't": "must not",
    # 不带撇号的常见口语写法也视为等价（仍是文本归一，不是语音识别）
    "im": "i am", "ive": "i have", "dont": "do not", "doesnt": "does not",
    "didnt": "did not", "isnt": "is not", "wasnt": "was not", "werent": "were not",
    "cant": "can not", "couldnt": "could not", "wont": "will not",
    "wouldnt": "would not", "shouldnt": "should not", "its": "it is",
    "thats": "that is", "theres": "there is", "youre": "you are",
    "theyre": "they are", "weve": "we have", "youve": "you have",
}
# 数字归一：数字/数字词统一成英文单词形式（"8" -> "eight"、"30" -> "thirty"），
# 这样 "six" 与 "6" 等价，同时拼写规则仍然作用在真实英文单词上（如 six vs sixx）。
_WORD_FOR_DIGIT = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
    "10": "ten", "11": "eleven", "12": "twelve", "13": "thirteen",
    "14": "fourteen", "15": "fifteen", "16": "sixteen", "17": "seventeen",
    "18": "eighteen", "19": "nineteen", "20": "twenty", "30": "thirty",
    "40": "forty", "50": "fifty", "60": "sixty", "70": "seventy",
    "80": "eighty", "90": "ninety",
}
_TENS_WORD = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty",
              6: "sixty", 7: "seventy", 8: "eighty", 9: "ninety"}
_UNIT_WORD = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five",
              6: "six", 7: "seven", 8: "eight", 9: "nine"}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
         "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_UNITS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
          "six": 6, "seven": 7, "eight": 8, "nine": 9}


def _canonical_number(token):
    """把纯数字或 21-99 的两位数字规范成英文单词形式；其它原样返回。"""
    if token in _WORD_FOR_DIGIT:
        return _WORD_FOR_DIGIT[token]
    if token.isdigit() and len(token) == 2 and token[0] != "0":
        n = int(token)
        if 21 <= n <= 99 and n % 10 != 0:
            return _TENS_WORD[n // 10] + _UNIT_WORD[n % 10]
    return token


_COMPOUND_RE = re.compile(
    r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[-\s]+"
    r"(one|two|three|four|five|six|seven|eight|nine)\b")
# 弱读功能词：漏写时给一句规则提示（不是语音识别）
_FUNCTION_WORDS = {
    "a", "an", "the", "to", "of", "for", "from", "at", "and", "can", "was",
    "were", "are", "as", "have", "has", "had", "do", "does", "your", "some",
    "with", "me", "you", "is", "in", "on", "be", "been", "am", "or",
}


def normalize_text(text):
    """小写、统一撇号、展开缩写、数字归一、去标点（保留词内撇号）、折叠空白。"""
    s = (text or "").lower().replace("\u2019", "'").replace("\u2018", "'")

    def _compound(m):
        return str(_TENS[m.group(1)] + _UNITS[m.group(2)])

    s = _COMPOUND_RE.sub(_compound, s)
    # 去掉英文标点（撇号保留给缩写）
    s = re.sub(r"[^a-z0-9'\s]+", " ", s)
    tokens = []
    for raw in s.split():
        tok = raw.strip("'")
        if not tok:
            continue
        words = _CONTRACTIONS[tok].split() if tok in _CONTRACTIONS else [tok]
        for w in words:
            tokens.append(_canonical_number(w))
    return tokens


# 兼容旧名称（设计文档里简写为 normalize）
normalize = normalize_text


def _edit_distance(a, b):
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (0 if ca == cb else 1)))
        prev = cur
    return prev[-1]


def _vowel_consonant_skeleton(word):
    vowels = "".join(sorted(ch for ch in word if ch in "aeiouy"))
    consonants = "".join(sorted(ch for ch in word if ch.isalpha() and ch not in "aeiouy"))
    return consonants, vowels


def _soundex(word):
    """简化版 Soundex（仅用于「疑似听错」的启发式提示，不是语音识别）。"""
    if not word or not word[0].isalpha():
        return ""
    mapping = {}
    for chars, digit in (("bfpv", "1"), ("cgjkqsxz", "2"), ("dt", "3"),
                         ("l", "4"), ("mn", "5"), ("r", "6")):
        for ch in chars:
            mapping[ch] = digit
    first = word[0].upper()
    digits = []
    prev = mapping.get(word[0], "")
    for ch in word[1:]:
        d = mapping.get(ch, "")
        if d and d != prev:
            digits.append(d)
        prev = d
    return (first + "".join(digits) + "000")[:4]


def _classify_substitution(ref_word, hyp_word):
    """把一个「原文词 -> 用户写的词」的替换分为 spelling 或 wrong。

    规则只基于字母文本：
    - 拼写错误（规则判断）：辅音骨架与元音骨架都相同（字母重排/多寡），
      或只差 1 个字母且首字母相同。
    - 疑似听错（启发式判断）：辅音骨架相同但元音不同，或 Soundex 相同，
      或其余不同词（可能是听错）。只是启发式提示，不代表系统做了语音识别。
    """
    c_ref, v_ref = _vowel_consonant_skeleton(ref_word)
    c_hyp, v_hyp = _vowel_consonant_skeleton(hyp_word)
    ed = _edit_distance(ref_word, hyp_word)
    if c_ref and c_ref == c_hyp and v_ref == v_hyp:
        return "spelling", "拼写错误（规则判断）：字母拼写不同，但字母组成骨架一致"
    if ed == 1 and ref_word[:1] == hyp_word[:1]:
        return "spelling", "拼写错误（规则判断）：只差一个字母且首字母相同"
    if (c_ref and c_ref == c_hyp) or (
            _soundex(ref_word) and _soundex(ref_word) == _soundex(hyp_word)):
        return "wrong", "疑似听错（启发式判断）：元音或近音容易混淆（依据字母规则，不是语音识别）"
    return "wrong", "疑似听错（启发式判断）：与原文单词不同（依据文本比对，不是语音识别）"


def _align(ref_tokens, hyp_tokens):
    """词级 Levenshtein 对齐，返回 [("eq"|"sub"|"del"|"ins", i, j), ...]。"""
    n, m = len(ref_tokens), len(hyp_tokens)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        dp[i][0] = i
    for j in range(m + 1):
        dp[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost = 0 if ref_tokens[i - 1] == hyp_tokens[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j - 1] + cost,
                           dp[i - 1][j] + 1,
                           dp[i][j - 1] + 1)
    ops = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0:
            cost = 0 if ref_tokens[i - 1] == hyp_tokens[j - 1] else 1
            if dp[i][j] == dp[i - 1][j - 1] + cost:
                ops.append(("eq" if cost == 0 else "sub", i - 1, j - 1))
                i -= 1
                j -= 1
                continue
        if i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            ops.append(("del", i - 1, None))
            i -= 1
        else:
            ops.append(("ins", None, j - 1))
            j -= 1
    ops.reverse()
    return ops


def compare_text(ref_text, hyp_text):
    """文本比对核心。返回 {ref_text, user_text, score, is_perfect, counts, items, labels}。

    输入没有可识别英文单词时抛 ValueError（由上层转成 400 中文提示）。
    """
    ref_tokens = normalize_text(ref_text)
    hyp_tokens = normalize_text(hyp_text)
    if not ref_tokens:
        raise ValueError("原文为空，无法比对")
    if not hyp_tokens:
        raise ValueError("答案里没有可识别的英文单词，请用英文听写")
    ops = _align(ref_tokens, hyp_tokens)
    counts = {"ok": 0, "missing": 0, "wrong": 0, "spelling": 0, "extra": 0}
    items = []
    for op, i, j in ops:
        if op == "eq":
            counts["ok"] += 1
            items.append({"type": "ok", "ref": ref_tokens[i], "hyp": hyp_tokens[j],
                          "ref_index": i, "hyp_index": j,
                          "label": TYPE_LABELS["ok"], "note": ""})
        elif op == "sub":
            kind, note = _classify_substitution(ref_tokens[i], hyp_tokens[j])
            counts[kind] += 1
            items.append({"type": kind, "ref": ref_tokens[i], "hyp": hyp_tokens[j],
                          "ref_index": i, "hyp_index": j,
                          "label": TYPE_LABELS[kind], "note": note})
        elif op == "del":
            w = ref_tokens[i]
            counts["missing"] += 1
            if w in _FUNCTION_WORDS:
                note = "漏写：功能词常弱读，容易一带而过（规则提示）"
            else:
                note = "漏写：原文里有这个词，答案中没有"
            items.append({"type": "missing", "ref": w, "hyp": None,
                          "ref_index": i, "hyp_index": None,
                          "label": TYPE_LABELS["missing"], "note": note})
        else:  # ins
            counts["extra"] += 1
            items.append({"type": "extra", "ref": None, "hyp": hyp_tokens[j],
                          "ref_index": None, "hyp_index": j,
                          "label": TYPE_LABELS["extra"],
                          "note": "多写：原文里没有这个词"})
    ok = counts["ok"]
    # 得分 = 命中词数 ÷ 原文与答案中较多的一方（多写也会扣分，避免"多写却 100 分"）
    score = int(round(ok / max(len(ref_tokens), len(hyp_tokens), 1) * 100))
    is_perfect = (counts["missing"] + counts["wrong"]
                  + counts["spelling"] + counts["extra"]) == 0
    return {
        "ref_text": ref_text,
        "user_text": hyp_text,
        "score": score,
        "is_perfect": is_perfect,
        "counts": counts,
        "items": items,
        "labels": dict(TYPE_LABELS),
        "ref_token_count": len(ref_tokens),
    }


# ---- 题库加载 ----
def _data_path():
    return os.environ.get("LISTENING_DATA_PATH") or _DEFAULT_DATA_PATH


def load_questions(force=False):
    """读取题库；文件缺失或损坏时返回 []（由上层给出明确错误）。"""
    path = _data_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return []
    if (not force and _cache["path"] == path and _cache["mtime"] == mtime
            and _cache["items"] is not None):
        return _cache["items"]
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except Exception:
        return []
    raw_items = doc.get("items") if isinstance(doc, dict) else None
    items = []
    seen = set()
    if isinstance(raw_items, list):
        for q in raw_items:
            if not isinstance(q, dict):
                continue
            qid = str(q.get("id") or "").strip()
            text = str(q.get("text") or "").strip()
            focus = q.get("focus")
            if not qid or not text or focus not in FOCUS_VALUES or qid in seen:
                continue
            seen.add(qid)
            items.append(q)
    items.sort(key=lambda x: str(x["id"]))
    _cache.update({"path": path, "mtime": mtime, "items": items,
                   "by_id": {q["id"]: q for q in items}})
    return items


def get_question(qid):
    load_questions()
    by_id = _cache.get("by_id") or {}
    return by_id.get(str(qid or "").strip())


def get_question_public(q):
    """返回不含原文/翻译/训练点的题目信息（听写前用）。"""
    return {
        "id": q["id"],
        "focus": q["focus"],
        "focus_zh": FOCUS_ZH.get(q["focus"], q["focus"]),
        "difficulty": int(q.get("difficulty") or 1),
        "has_slow": True,
        "has_normal": True,
    }


def data_summary():
    items = load_questions()
    counts = {f: 0 for f in FOCUS_VALUES}
    for q in items:
        counts[q["focus"]] = counts.get(q["focus"], 0) + 1
    return {"total": len(items), "by_focus": counts}


# ---- 组卷 ----
def build_quiz(focus="all", count=QUIZ_SIZE, rng=None):
    """组卷：不返回原文 text；返回 {focus, focus_zh, count, items, fallback, message}。"""
    if focus not in QUIZ_FOCUS_VALUES:
        raise ValueError("focus 参数不合法（可选：all / weak_form / linking / stress / review）")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > MAX_QUIZ_COUNT:
        raise ValueError("count 必须是 1 到 10 之间的整数")
    items = load_questions()
    if not items:
        raise ValueError("听力题库为空或读取失败，请检查 data/listening.json")
    rng = rng or random
    by_id = {q["id"]: q for q in items}
    try:
        recent = set(db.get_recent_listening_question_ids(20))
    except Exception:
        recent = set()

    def _ordered(pool):
        pool = [q for q in pool if q["id"] not in chosen]
        rng.shuffle(pool)
        unseen = [q for q in pool if q["id"] not in recent]
        seen = [q for q in pool if q["id"] in recent]
        return unseen + seen

    chosen = []
    chosen_ids = set()
    fallback = False
    message = ""
    if focus == "review":
        try:
            pending = db.get_listening_mistakes(limit=50, only_pending=True)
        except Exception:
            pending = []
        for m in pending:
            if len(chosen) >= count:
                break
            q = by_id.get(m.get("question_id"))
            if q and q["id"] not in chosen_ids:
                chosen.append(q)
                chosen_ids.add(q["id"])
        if not chosen:
            fallback = True
            message = "暂无待复习的听力错题，已为你安排新题。"
        elif len(chosen) < count:
            message = f"待复习错题不足 {count} 句，已用新题补齐。"
        for q in _ordered(items):
            if len(chosen) >= count:
                break
            chosen.append(q)
            chosen_ids.add(q["id"])
    else:
        pool = items if focus == "all" else [q for q in items if q["focus"] == focus]
        for q in _ordered(pool):
            if len(chosen) >= count:
                break
            chosen.append(q)
            chosen_ids.add(q["id"])
        # 若该方向题量不足（例如扩展前），用其它方向补齐
        if len(chosen) < count:
            for q in _ordered(items):
                if len(chosen) >= count:
                    break
                chosen.append(q)
                chosen_ids.add(q["id"])
    return {
        "focus": focus,
        "focus_zh": QUIZ_FOCUS_ZH.get(focus, focus),
        "count": len(chosen),
        "items": [get_question_public(q) for q in chosen],
        "fallback": fallback,
        "message": message,
    }


# ---- 音频 ----
def get_audio(qid, rate="normal"):
    """返回 (path, err)；err 为 None 表示成功。"""
    if rate not in RATE_WPM:
        raise ValueError("rate 参数不合法（可选：normal / slow）")
    q = get_question(qid)
    if not q:
        raise LookupError("听力题目不存在")
    path, err = voice_service.ensure_listening_audio(q["text"], RATE_WPM[rate])
    if not path:
        return None, err or "语音合成失败"
    return path, None


# ---- 提交与统计 ----
def submit_answer(question_id, answer, rate="normal", plays=0):
    """校验答案、文本比对、写库（成绩 + 错题 upsert 同一事务）。"""
    qid = str(question_id or "").strip()
    if not qid:
        raise ValueError("question_id 不能为空")
    if not isinstance(answer, str):
        raise ValueError("answer 必须是文本")
    ans = answer.strip()
    if not ans:
        raise ValueError("请先输入你听到的内容")
    if len(ans) > 1000:
        raise ValueError("答案太长了（最多 1000 个字符）")
    if rate not in SUBMIT_RATES:
        raise ValueError("rate 参数不合法（可选：normal / slow / mixed）")
    if isinstance(plays, bool) or not isinstance(plays, int) or plays < 0 or plays > 999:
        raise ValueError("plays 必须是 0 到 999 之间的整数")
    q = get_question(qid)
    if not q:
        raise LookupError("听力题目不存在")
    result = compare_text(q["text"], ans)
    tips = []
    for k in ("weak_points", "linking_points"):
        for t in (q.get(k) or []):
            if isinstance(t, str) and t.strip():
                tips.append(t.strip())
    stress_words = [w for w in (q.get("stress_words") or []) if isinstance(w, str)]
    if stress_words:
        tips.append("重音词：" + " / ".join(stress_words))
    counts = result["counts"]
    mistake_types = [t for t in ("spelling", "wrong", "missing", "extra") if counts.get(t, 0) > 0]
    wrong_words = []
    for it in result["items"]:
        if it["type"] != "ok":
            wrong_words.append({"type": it["type"], "label": TYPE_LABELS[it["type"]],
                                "ref": it["ref"], "hyp": it["hyp"]})
    detail = {"items": result["items"], "counts": counts}
    record_id, mistake_id = db.add_listening_record(
        question_id=q["id"], focus=q["focus"], ref_text=q["text"], user_text=ans,
        score=result["score"], is_perfect=result["is_perfect"],
        missing_count=counts["missing"], wrong_count=counts["wrong"],
        spelling_count=counts["spelling"], extra_count=counts["extra"],
        rate=rate, plays=plays, detail=detail,
        mistake_types=mistake_types, wrong_words=wrong_words, tips=tips)
    return {
        "record_id": record_id,
        "question_id": q["id"],
        "focus": q["focus"],
        "focus_zh": FOCUS_ZH.get(q["focus"], q["focus"]),
        "ref_text": q["text"],
        "user_text": ans,
        "zh": q.get("zh", ""),
        "score": result["score"],
        "is_perfect": result["is_perfect"],
        "counts": counts,
        "items": result["items"],
        "labels": result["labels"],
        "tips": tips,
        "stress_words": stress_words,
        "rate": rate,
        "plays": plays,
        "added_to_review": not result["is_perfect"],
        "mistake_types": mistake_types,
        "mistake_id": mistake_id,
    }


def history_view(limit=20):
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
        raise ValueError("limit 必须是 1 到 100 之间的整数")
    return {"items": db.get_listening_history(limit), "stats": db.get_listening_stats()}


def mistakes_view(limit=50):
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
        raise ValueError("limit 必须是 1 到 200 之间的整数")
    return {"items": db.get_listening_mistakes(limit, only_pending=True)}


def mark_reviewed(mistake_id):
    if isinstance(mistake_id, bool) or not isinstance(mistake_id, int) or mistake_id < 1:
        raise ValueError("mistake_id 必须是正整数")
    ok = db.mark_listening_mistake_reviewed(mistake_id)
    if not ok:
        raise LookupError("错题记录不存在")
    return {"ok": True, "mistake_id": mistake_id}
