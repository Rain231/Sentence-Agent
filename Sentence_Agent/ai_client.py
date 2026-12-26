# -*- coding: utf-8 -*-
"""
AI 模型调用封装层
=================
职责：
1. 抽象统一的「评分/判句」接口，方便更换底层模型。
2. 默认提供内置规则评分引擎（RuleBasedScorer），无需 API Key 即可完整运行。
3. 预留外部 LLM 接口（通过环境变量配置），不把 API Key 写死在代码中。

V1.0.1 修复（K-06 / K-07）：
- 规则命中时一律判错，不再被高相似度掩盖；
- 主谓一致、be + 动词-ing、不可数名词、第三人称 don't→doesn't 等规则补齐；
- 只对常见动词词典做词形变化建议，不再对任意单词生成不存在的形式（如 everies/dons）；
- 提供 suggest_correction() 本地纠错函数，口语本地模板与评分引擎共用同一套规则。
"""

import os
import re
import difflib


# ---------------------------------------------------------------------------
# 统一结果结构
# ---------------------------------------------------------------------------
class EvalResult:
    """评分结果。"""
    def __init__(self, correct, correct_answer, errors, explanation,
                 similar_sentence="", error_types=None):
        self.correct = correct                    # 是否完全正确
        self.correct_answer = correct_answer      # 正确表达
        self.errors = errors                      # 具体错误列表 [(位置/词, 说明)]
        self.explanation = explanation            # 简单中文语法解释
        self.similar_sentence = similar_sentence  # 相似练习句
        self.error_types = error_types or []      # 错误类型（用于专项统计）


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def normalize(text):
    """规范化：去首尾空格、压缩多余空格、统一标点。"""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    if not text:
        return ""
    t = text.strip().lower()
    t = re.sub(r"\s+", " ", t)
    # 统一中文标点到英文
    t = t.replace("，", ",").replace("。", ".").replace("！", "!").replace("？", "?")
    t = re.sub(r"[.,!?]+$", "", t)
    t = t.strip()
    return t


def _tokenize(text):
    return re.findall(r"[a-zA-Z']+", text.lower())


# ---------------------------------------------------------------------------
# 常见动词词典（主谓一致与本地纠错只对词典内的词做变形，避免造假词）
# ---------------------------------------------------------------------------
_BASE_TO_THIRD = {
    "like": "likes", "drink": "drinks", "eat": "eats", "go": "goes", "do": "does",
    "have": "has", "want": "wants", "need": "needs", "live": "lives", "work": "works",
    "get": "gets", "make": "makes", "take": "takes", "come": "comes", "see": "sees",
    "say": "says", "know": "knows", "think": "thinks", "look": "looks", "use": "uses",
    "find": "finds", "give": "gives", "tell": "tells", "read": "reads", "write": "writes",
    "speak": "speaks", "listen": "listens", "walk": "walks", "run": "runs", "swim": "swims",
    "buy": "buys", "sell": "sells", "help": "helps", "start": "starts", "finish": "finishes",
    "study": "studies", "try": "tries", "carry": "carries", "cry": "cries", "fly": "flies",
    "open": "opens", "close": "closes", "love": "loves", "hate": "hates",
    "remember": "remembers", "forget": "forgets", "understand": "understands",
    "believe": "believes", "feel": "feels", "sleep": "sleeps", "cook": "cooks",
    "clean": "cleans", "drive": "drives", "ride": "rides", "sit": "sits", "stand": "stands",
    "wait": "waits", "meet": "meets", "visit": "visits", "call": "calls", "ask": "asks",
    "answer": "answers", "teach": "teaches", "learn": "learns", "practice": "practices",
    "enjoy": "enjoys", "dance": "dances", "sing": "sings", "draw": "draws", "paint": "paints",
    "send": "sends", "bring": "brings", "put": "puts", "cut": "cuts", "let": "lets",
    "cost": "costs", "pay": "pays", "spend": "spends", "wear": "wears", "wake": "wakes",
    "watch": "watches", "wash": "washes", "play": "plays", "stay": "stays",
    "travel": "travels", "move": "moves", "turn": "turns", "stop": "stops",
    "keep": "keeps", "hold": "holds", "follow": "follows", "happen": "happens",
    "change": "changes", "grow": "grows", "talk": "talks", "agree": "agrees",
    "seem": "seems", "smile": "smiles", "share": "shares", "choose": "chooses",
}
_THIRD_TO_BASE = {v: k for k, v in _BASE_TO_THIRD.items()}

# 常见不可数名词（没有复数形式）
_UNCOUNTABLE = {
    "milk", "water", "bread", "rice", "information", "advice", "money", "coffee",
    "tea", "cheese", "meat", "food", "juice", "sugar", "salt", "butter", "homework",
    "news", "music", "weather", "air", "soup",
}

# 以 -ing 结尾但不是动词的名词，避免误判
_ING_NOUNS = {
    "morning", "evening", "something", "anything", "nothing", "everything", "thing",
    "spring", "king", "ring", "wing", "string", "building", "meeting", "clothing",
    "ceiling", "during",
}

_BE_FOR_SUBJECT = {
    "i": "am", "he": "is", "she": "is", "it": "is",
    "you": "are", "we": "are", "they": "are",
}

# be + 这些动词常表示状态/系表结构（如 is like / are like），不当作「be + 原形」错误
_STATIVE_VERBS = {
    "like", "love", "want", "know", "need", "have", "believe", "understand",
    "remember", "forget", "hate", "feel",
}

# 常见不规则过去式
_PAST_IRREGULAR = {
    "go": "went", "eat": "ate", "see": "saw", "drink": "drank", "have": "had",
    "do": "did", "take": "took", "come": "came", "buy": "bought", "get": "got",
    "make": "made", "give": "gave", "say": "said", "tell": "told", "think": "thought",
    "know": "knew", "run": "ran", "swim": "swam", "write": "wrote", "read": "read",
    "speak": "spoke", "sleep": "slept", "find": "found", "feel": "felt", "leave": "left",
    "meet": "met", "sit": "sat", "stand": "stood", "put": "put", "cut": "cut",
    "let": "let", "sing": "sang", "draw": "drew", "fly": "flew", "ride": "rode",
    "drive": "drove", "wake": "woke", "wear": "wore", "spend": "spent", "send": "sent",
    "pay": "paid", "teach": "taught", "catch": "caught", "begin": "began",
    "forget": "forgot", "bring": "brought", "hear": "heard", "keep": "kept",
    "win": "won", "lose": "lost", "fall": "fell", "become": "became", "grow": "grew",
}


def _is_known_ing(word):
    """word 是否是词典内动词的 -ing 形式（排除 morning/something 等名词）。"""
    if not word or word in _ING_NOUNS or not word.endswith("ing") or len(word) <= 4:
        return False
    stem = word[:-3]
    if stem in _BASE_TO_THIRD or stem + "e" in _BASE_TO_THIRD:
        return True
    if len(stem) >= 2 and stem[-1] == stem[-2] and stem[:-1] in _BASE_TO_THIRD:
        return True  # swimming / running / sitting
    return False


def _base_of_ing(word):
    """已知 -ing 形式 → 动词原形。"""
    stem = word[:-3]
    if stem in _BASE_TO_THIRD:
        return stem
    if stem + "e" in _BASE_TO_THIRD:
        return stem + "e"
    if len(stem) >= 2 and stem[-1] == stem[-2] and stem[:-1] in _BASE_TO_THIRD:
        return stem[:-1]
    return stem


def _ing_form(verb):
    """动词原形 → -ing 形式（只对词典内动词调用）。"""
    if verb.endswith("ie"):
        return verb[:-2] + "ying"
    if verb.endswith("e") and not verb.endswith(("ee", "ye", "oe")):
        return verb[:-1] + "ing"
    if (len(verb) >= 3 and verb[-1] not in "aeiouwxy"
            and verb[-2] in "aeiou" and verb[-3] not in "aeiou"):
        return verb + verb[-1] + "ing"
    return verb + "ing"


def _past_form(verb):
    """动词原形 → 过去式（只对词典内动词调用）。"""
    if verb in _PAST_IRREGULAR:
        return _PAST_IRREGULAR[verb]
    if verb.endswith("e"):
        return verb + "d"
    if verb.endswith("y") and len(verb) > 1 and verb[-2] not in "aeiou":
        return verb[:-1] + "ied"
    if verb in ("stop", "plan", "shop", "drop"):
        return verb + verb[-1] + "ed"
    return verb + "ed"


def _third_of_ing(word):
    """-ing 形式 → 第三人称单数形式（用于提示）。"""
    base = _base_of_ing(word)
    return _BASE_TO_THIRD.get(base, base)


class RuleBasedScorer:
    """
    内置规则评分引擎。
    基于与参考答案的对比 + 常见语法错误规则，给出：
    - 是否正确的判断
    - 正确表达
    - 具体错误定位
    - 简单中文语法解释
    - 相似练习句
    """

    # 常见语法错误规则：(正则, 错误类型, 中文解释)
    ERROR_RULES = [
        (r"\b(do|does|did|will|can|must|should|would|could)\s+(?!us\b|it\b|me\b|him\b|her\b|them\b|is\b|was\b|has\b|does\b|goes\b)([a-z]+(?:s|es|ed))\b",
         "助动词后动词原形", "助动词（do/did/will/can 等）后面要用动词原形，不能加 s/es/ed。"),
        (r"\bi\s+am\s+agree\b", "动词形式", "agree 是动词，前面不用 am，直接说 I agree。"),
        (r"\bi is\b|\bhe are\b|\bshe are\b|\bthey is\b|\bwe is\b|\bit are\b|\byou is\b|\b(they|we|you) was\b",
         "be 动词", "be 动词要跟主语搭配：I am、he/she/it is、you/we/they are。"),
        (r"\b(he|she|it)\s+(am|were)\b|\bi\s+(is|are|were)\b",
         "be 动词", "be 动词时态/人称搭配有误，注意主谓一致。"),
        (r"\b(how much)\s+(\w+)\s+are\b",
         "可数/不可数", "How much 用于不可数名词，可数名词复数要用 How many。"),
        (r"\bgo to home\b", "介词", "go home 中 home 是副词，前面不加 to。"),
        (r"\blet\s+\w+\s+to\s", "let 用法", "let 是使役动词，后面接动词原形，不加 to。"),
    ]

    # ------------------------------------------------------------------
    def _raw_rule_hits(self, text):
        """对句子运行全部规则，返回 [(错误片段, 中文解释, 错误类型)]。"""
        hits = []

        def add(token, explain, etype):
            if not any(h[0] == token and h[1] == explain for h in hits):
                hits.append((token, explain, etype))

        toks = _tokenize(text)

        # 1) 正则规则
        for pattern, etype, explain in self.ERROR_RULES:
            m = re.search(pattern, text)
            if m:
                add(m.group(0), explain, etype)

        # 2) 助动词 + （主语 +）第三人称单数/过去式，如 does she likes / will goes
        aux = {"do", "does", "did", "don't", "doesn't", "didn't",
               "will", "can", "must", "should", "would", "could"}
        pronouns = {"i", "you", "he", "she", "it", "we", "they"}
        for i, tok in enumerate(toks):
            if tok in aux:
                j = i + 1
                if tok in ("do", "does", "did") and j < len(toks) and toks[j] in pronouns:
                    j += 1
                if j < len(toks) and toks[j] in _THIRD_TO_BASE:
                    base = _THIRD_TO_BASE[toks[j]]
                    add(" ".join(toks[i:j + 1]),
                        f"助动词 {tok} 后面要用动词原形 {base}。", "助动词后动词原形")

        # 3) 主谓一致：he/she/it 后接动词原形 / don't / -ing；I/you/we/they 后接第三人称单数
        for i in range(len(toks) - 1):
            subj, nxt = toks[i], toks[i + 1]
            if subj in ("he", "she", "it"):
                if nxt in ("don't", "dont"):
                    add(f"{subj} {nxt}",
                        f"第三人称单数主语 {subj} 后面要用 doesn't，如 {subj} doesn't like ...。",
                        "主谓一致")
                elif nxt in _BASE_TO_THIRD:
                    add(f"{subj} {nxt}",
                        f"第三人称单数主语后面的动词要用第三人称单数形式，如 {subj} {_BASE_TO_THIRD[nxt]}。",
                        "主谓一致")
                elif _is_known_ing(nxt):
                    add(f"{subj} {nxt}",
                        f"主语 {subj} 后面不能直接跟 -ing 动词，缺少 be 动词："
                        f"应说 {subj} {_BE_FOR_SUBJECT[subj]} {nxt}；"
                        f"若是一般现在时，用 {subj} {_third_of_ing(nxt)}。",
                        "be 动词")
            elif subj in ("i", "you", "we", "they"):
                if nxt in _THIRD_TO_BASE:
                    add(f"{subj} {nxt}",
                        f"主语 {subj} 后面的动词要用原形，如 {subj} {_THIRD_TO_BASE[nxt]}。",
                        "主谓一致")

        # 4) be + 动词原形（排除 is like 等系表结构）
        for i in range(len(toks) - 1):
            if toks[i] in ("am", "is", "are", "was", "were"):
                v = toks[i + 1]
                if v in _BASE_TO_THIRD and v not in _STATIVE_VERBS:
                    add(f"{toks[i]} {v}",
                        f"be 动词后面不能直接跟动词原形，应改为 be + 动词-ing：{toks[i]} {_ing_form(v)}；"
                        f"或用一般现在时第三人称单数 {_BASE_TO_THIRD[v]}。",
                        "be 动词")

        # 5) 不可数名词复数（milks / breads 等）
        for tok in toks:
            if tok.endswith("s") and tok[:-1] in _UNCOUNTABLE:
                add(tok, f"{tok[:-1]} 是不可数名词，没有复数形式 {tok}，应说 {tok[:-1]}。",
                    "可数/不可数")

        # 6) a few + 不可数 / a little + 可数名词复数
        for i in range(len(toks) - 2):
            if toks[i] == "a" and toks[i + 1] == "few" and toks[i + 2] in _UNCOUNTABLE:
                add(f"a few {toks[i + 2]}",
                    f"{toks[i + 2]} 是不可数名词，要用 a little {toks[i + 2]}。",
                    "a few/a little")
            if toks[i] == "a" and toks[i + 1] == "little":
                w = toks[i + 2]
                if (w.endswith("s") and w not in _UNCOUNTABLE
                        and not w.endswith(("ss", "us", "is", "ous"))):
                    add(f"a little {w}", f"{w} 是可数名词复数，要用 a few {w}。",
                        "a few/a little")

        # 7) want + 动词-ing
        for i in range(len(toks) - 1):
            if toks[i] == "want" and _is_known_ing(toks[i + 1]):
                base = _base_of_ing(toks[i + 1])
                add(f"want {toks[i + 1]}", f"want 后面要接 to do，如 want to {base}。",
                    "want 用法")

        return hits

    def _rule_errors(self, u, r):
        """对用户答案跑规则；参考答案本身也有的同款结构不判错。"""
        ref_tokens = {tok for tok, _, _ in self._raw_rule_hits(r)}
        errors = []
        error_types = []
        for token, explain, etype in self._raw_rule_hits(u):
            if token in ref_tokens:
                continue
            errors.append((token, explain))
            if etype not in error_types:
                error_types.append(etype)
        return errors, error_types

    def evaluate(self, user_answer, reference, topic_type="sentence",
                 word=None, ref_zh="", chapter=""):
        u = normalize(user_answer)
        r = normalize(reference)
        if not r and reference:
            reference = str(reference)

        if not u:
            return EvalResult(False, reference, [("空答案", "没有输入内容")],
                              "请先输入你的英文句子再提交。", error_types=["未作答"])

        # 完全一致（含大小写/标点忽略）
        if u == r:
            return EvalResult(True, reference, [],
                              "完全正确！表达地道。", error_types=[])

        # 规则检查（命中任何规则 = 判错，不再被高相似度掩盖）
        errors, error_types = self._rule_errors(u, r)

        ratio = difflib.SequenceMatcher(None, u, r).ratio()

        # 拼写/漏词检查：无规则错误且相似度偏低时，找参考答案有、用户缺失的实义词
        if not errors and ratio < 0.85:
            ref_words = set(_tokenize(r)) - {
                "a", "an", "the", "to", "of", "is", "are", "was", "were", "i",
                "you", "he", "she", "it", "we", "they", "and", "but", "or",
                "do", "does", "did",
            }
            user_words = set(_tokenize(u))
            missing = ref_words - user_words
            if missing:
                errors.append(("缺少词", f"可能漏掉了关键词：{'、'.join(sorted(missing))}"))
                if "漏词" not in error_types:
                    error_types.append("漏词")

        if errors:
            return EvalResult(False, reference, errors, self._build_explanation(errors),
                              self._make_similar(reference, topic_type, word, ref_zh),
                              error_types)

        if ratio >= 0.92:
            return EvalResult(True, reference, [],
                              "很好，基本正确！可以再注意一下表达的自然度。", error_types=[])

        if ratio >= 0.75:
            # 意思接近但表达不够标准
            return EvalResult(False, reference,
                              [("表达", "意思接近，但表达不够地道，可对照参考答案调整")],
                              "大意对了，但和标准表达有差距。", error_types=["表达不地道"])

        errors = [("整体", "与参考答案差异较大，请对照正确答案检查用词和语序")]
        explanation = self._build_explanation(errors)
        similar = self._make_similar(reference, topic_type, word, ref_zh)
        return EvalResult(False, reference, errors, explanation, similar, error_types)

    def _build_explanation(self, errors):
        parts = []
        for token, explain in errors:
            parts.append(f"「{token}」：{explain}")
        return "；".join(parts)

    # 第三人称单数助动词/be 动词映射
    _3rd_aux = {
        "do": "does", "does": "does", "don't": "doesn't", "doesn't": "doesn't",
        "have": "has", "has": "has", "am": "is", "was": "was",
    }
    _plural_aux = {
        "does": "do", "doesn't": "don't", "has": "have", "is": "are",
    }

    def _make_similar(self, reference, topic_type, word=None, ref_zh=""):
        """生成相似练习句（替换主语并保持主谓一致）。"""
        r = reference

        def swap_subject(new_subj, is_singular):
            """替换主语，并调整紧跟的助动词/be 动词保持主谓一致。"""
            rest = r
            for old in ["I ", "She ", "He ", "They ", "We ", "My mom ", "My dad ",
                        "My cat ", "My dog ", "It ", "You "]:
                if r.startswith(old):
                    rest = r[len(old):]
                    break
            # 调整 rest 开头的动词
            words = rest.split(" ", 1)
            if words:
                head = words[0].strip()
                key = head.rstrip(".,!?").lower()
                if is_singular:
                    rep = self._3rd_aux.get(key)
                else:
                    rep = self._plural_aux.get(key)
                if rep:
                    # 保留原大小写风格
                    if head[0].isupper():
                        rep = rep.capitalize()
                    words[0] = rep + (head[len(head.rstrip(".,!?")):] if head.rstrip(".,!?") != head else "")
                    rest = (" ".join(words))
            return new_subj + rest

        # 主语替换（保持主谓一致）
        swaps = [
            ("I ", "She ", True), ("She ", "He ", True), ("He ", "She ", True),
            ("They ", "We ", False), ("We ", "They ", False),
            ("My mom ", "My dad ", True), ("My cat ", "My dog ", True),
        ]
        for old, new, singular in swaps:
            if r.startswith(old):
                return swap_subject(new, singular)

        # 末尾名词替换
        tail_swaps = [("cheese", "bread"), ("dinner", "lunch"), ("shoes", "hat"),
                      ("the beach", "the park"), ("tuna", "salmon")]
        for a, b in tail_swaps:
            if a in r:
                return r.replace(a, b, 1)
        return r


# ---------------------------------------------------------------------------
# 本地纠错（口语本地模板复用；只做有把握的规则修正）
# ---------------------------------------------------------------------------
_PAST_MARKERS = ("yesterday", "last night", "last week", "last year",
                 "last month", " ago", "this morning")

_AUX_SET = {"am", "is", "are", "was", "were", "do", "does", "did",
            "don't", "doesn't", "didn't", "will", "can", "must",
            "should", "would", "could", "have", "has", "had"}


def suggest_correction(text):
    """本地规则纠错。

    返回 (纠错后的句子, 中文说明)。没有把握纠正时返回 ("", "")。
    只对词典内动词/固定表达做修改，绝不会生成不存在的词形。
    """
    if not isinstance(text, str):
        return "", ""
    original = text.strip()
    if not original:
        return "", ""
    s = original
    notes = []

    def note(msg):
        if msg not in notes:
            notes.append(msg)

    def sub(pattern, repl, msg=None):
        nonlocal s
        new = re.sub(pattern, repl, s, flags=re.IGNORECASE)
        if new != s:
            s = new
            if msg:
                note(msg)
            return True
        return False

    # --- 固定表达 ---
    sub(r"\bi\s+am\s+agree\b", "I agree", "agree 是动词，前面不用 am。")
    m = re.search(r"\bi\s+very\s+like\s+([^.!?]+)", s, re.IGNORECASE)
    if m:
        obj = m.group(1).strip()
        s = s[:m.start()] + "I like " + obj + " very much" + s[m.end():]
        note("very 修饰 like 时，通常说 like ... very much。")
    sub(r"\bmore\s+better\b", "better", "better 已经是比较级，前面不用 more。")
    sub(r"\bgo\s+to\s+home\b", "go home", "home 是副词，前面不加 to。")
    sub(r"\barrive\s+to\b", "arrive at", "arrive 后面表示到达地点时，用 at 或 in。")
    sub(r"\barrive\s+the\b", "arrive at the", "arrive 后面表示到达地点时，用 at 或 in。")

    for _ in range(6):
        changed = False

        # 1) he/she/it + don't → doesn't
        if sub(r"\b(he|she|it)\s+don'?t\b", r"\1 doesn't",
               "第三人称单数主语（he/she/it）后面要用 doesn't。"):
            changed = True

        # 2) I/you/we/they + 第三人称单数动词 → 动词原形
        for m in list(re.finditer(r"\b(i|you|we|they)\s+([a-z']+)\b", s, re.IGNORECASE)):
            subj, verb = m.group(1), m.group(2).lower()
            if verb in _THIRD_TO_BASE:
                base = _THIRD_TO_BASE[verb]
                s = s[:m.start()] + subj + " " + base + s[m.end():]
                note(f"主语 {subj} 后面的动词用原形（{verb} → {base}）。")
                changed = True
                break

        # 3) he/she/it + 动词原形 → 第三人称单数
        for m in list(re.finditer(r"\b(he|she|it)\s+([a-z]+)\b", s, re.IGNORECASE)):
            subj, verb = m.group(1), m.group(2).lower()
            if verb in _BASE_TO_THIRD:
                third = _BASE_TO_THIRD[verb]
                s = s[:m.start()] + subj + " " + third + s[m.end():]
                note(f"第三人称单数主语后面的动词要加 s/es（{verb} → {third}）。")
                changed = True
                break

        # 4) 不可数名词复数 → 单数
        for m in list(re.finditer(r"\b([a-z]+s)\b", s, re.IGNORECASE)):
            w = m.group(1).lower()
            if w[:-1] in _UNCOUNTABLE:
                s = s[:m.start()] + w[:-1] + s[m.end():]
                note(f"{w[:-1]} 是不可数名词，没有复数形式 {w}。")
                changed = True
                break

        # 5) 主语 + -ing（缺 be 动词）→ 主语 + be + -ing
        for m in list(re.finditer(r"\b(i|he|she|it|you|we|they)\s+([a-z]+ing)\b", s, re.IGNORECASE)):
            subj, ing = m.group(1), m.group(2).lower()
            if _is_known_ing(ing):
                be = _BE_FOR_SUBJECT[subj.lower()]
                s = s[:m.start()] + subj + " " + be + " " + ing + s[m.end():]
                note(f"主语 {subj} 后面不能直接跟 -ing 动词，要加 be 动词"
                     f"（{subj} {be} {ing}）；若是一般现在时，用 {subj} {_third_of_ing(ing)}。")
                changed = True
                break

        # 6) be + 动词原形（非系表动词）→ be + -ing
        for m in list(re.finditer(r"\b(am|is|are|was|were)\s+([a-z]+)\b", s, re.IGNORECASE)):
            be, verb = m.group(1), m.group(2).lower()
            if verb in _BASE_TO_THIRD and verb not in _STATIVE_VERBS:
                s = s[:m.start()] + be + " " + _ing_form(verb) + s[m.end():]
                note(f"be 动词后不能直接跟动词原形，应改为 {be} {_ing_form(verb)}。")
                changed = True
                break

        # 7) want + -ing → want to + 动词原形
        for m in list(re.finditer(r"\bwant\s+([a-z]+ing)\b", s, re.IGNORECASE)):
            ing = m.group(1).lower()
            if _is_known_ing(ing):
                base = _base_of_ing(ing)
                s = s[:m.start()] + "want to " + base + s[m.end():]
                note(f"want 后面要接 to do，如 want to {base}。")
                changed = True
                break

        # 8) let sb to do → let sb do
        if sub(r"\blet\s+(\w+)\s+to\s+([a-z]+)", r"let \1 \2",
               "let 是使役动词，后面接动词原形，不加 to。"):
            changed = True

        # 9) a few + 不可数 / a little + 可数复数
        for m in list(re.finditer(r"\ba\s+few\s+([a-z]+)\b", s, re.IGNORECASE)):
            w = m.group(1).lower()
            if w in _UNCOUNTABLE:
                s = s[:m.start()] + "a little " + w + s[m.end():]
                note(f"{w} 是不可数名词，要用 a little {w}。")
                changed = True
                break
        for m in list(re.finditer(r"\ba\s+little\s+([a-z]+)\b", s, re.IGNORECASE)):
            w = m.group(1).lower()
            if (w.endswith("s") and w not in _UNCOUNTABLE
                    and not w.endswith(("ss", "us", "is", "ous"))):
                s = s[:m.start()] + "a few " + w + s[m.end():]
                note(f"{w} 是可数名词复数，要用 a few {w}。")
                changed = True
                break

        # 10) 有过去时间标志时，把主语后的一般现在时动词改为过去式
        if any(t in s.lower() for t in _PAST_MARKERS):
            m = re.search(r"\b(i|he|she|it|you|we|they)\s+([a-z']+)\b", s, re.IGNORECASE)
            if m:
                subj, verb = m.group(1), m.group(2).lower()
                if verb in ("am", "is", "are"):
                    past = "was" if subj.lower() in ("i", "he", "she", "it") else "were"
                    s = s[:m.start()] + subj + " " + past + s[m.end():]
                    note(f"有过去时间标志时，be 动词要用过去式（{verb} → {past}）。")
                    changed = True
                else:
                    base = None
                    if verb in _THIRD_TO_BASE:
                        base = _THIRD_TO_BASE[verb]
                    elif verb in _BASE_TO_THIRD:
                        base = verb
                    if base:
                        past = _past_form(base)
                        if past != verb:
                            s = s[:m.start()] + subj + " " + past + s[m.end():]
                            note(f"有 yesterday 等过去时间标志，动词要用过去式（{verb} → {past}）。")
                            changed = True

        if not changed:
            break

    s = re.sub(r"\s+", " ", s).strip()
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    if not re.search(r"[.!?]$", s):
        s += "."
    if normalize(s) == normalize(original):
        return "", ""
    zh = "；".join(n.rstrip("。") for n in notes)
    if zh:
        zh += "。"
    return s, zh


# ---------------------------------------------------------------------------
# 外部 LLM 接口（可选）
# ---------------------------------------------------------------------------
class LLMScorer(RuleBasedScorer):
    """
    通过环境变量配置的外部 LLM 评分器。
    环境变量：
        LLM_API_URL   — 兼容 OpenAI 风格 /chat/completions 的地址
        LLM_API_KEY   — API Key（不写死在代码中）
        LLM_MODEL     — 模型名
    未配置时自动回退到内置规则引擎。
    """
    def __init__(self):
        super().__init__()
        self.url = os.environ.get("LLM_API_URL", "")
        self.key = os.environ.get("LLM_API_KEY", "")
        self.model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
        self.enabled = bool(self.url and self.key)

    def evaluate(self, *args, **kwargs):
        if not self.enabled:
            return super().evaluate(*args, **kwargs)
        # 这里调用外部 LLM（示例，实际可替换）
        try:
            return self._call_llm(*args, **kwargs)
        except Exception:
            return super().evaluate(*args, **kwargs)

    def _call_llm(self, user_answer, reference, topic_type="sentence",
                  word=None, ref_zh="", chapter=""):
        import json
        import urllib.request
        prompt = (
            f"你是英语老师。用户做造句练习，请判断对错并给出反馈。\n"
            f"中文题：{ref_zh}\n参考答案：{reference}\n用户回答：{user_answer}\n"
            f"请用 JSON 返回：correct(bool), correct_answer(str), "
            f"errors(list of {token, explain}), explanation(str, 中文), "
            f"similar_sentence(str), error_types(list)。"
        )
        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        }).encode("utf-8")
        req = urllib.request.Request(
            self.url, data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.key}"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        # 提取 JSON
        m = re.search(r"\{.*\}", content, re.S)
        obj = json.loads(m.group(0)) if m else {}
        return EvalResult(
            obj.get("correct", False),
            obj.get("correct_answer", reference),
            obj.get("errors", []),
            obj.get("explanation", ""),
            obj.get("similar_sentence", ""),
            obj.get("error_types", []),
        )


_scorer = None


def get_scorer():
    """获取评分器单例。"""
    global _scorer
    if _scorer is None:
        _scorer = LLMScorer()
    return _scorer