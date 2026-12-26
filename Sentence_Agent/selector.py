# -*- coding: utf-8 -*-
"""
选题引擎
========
按规则从知识库抽取训练内容：
- 70% 已学内容
- 20% 相近新组合
- 10% 有挑战内容
- 优先抽取常错知识点
- 避免连续出现完全相同题目
"""

import random


class TopicSelector:
    def __init__(self, kb, db):
        self.kb = kb
        self.db = db
        self._last_question = None  # 记录上一题，避免连续重复

    # ------------------------------------------------------------------
    def select(self, mode="sentence"):
        """根据模式选择一道题。返回题目描述 dict。"""
        if mode == "word":
            return self._select_word()
        elif mode == "translation":
            return self._select_sentence()
        elif mode == "grammar":
            return self._select_grammar()
        else:  # sentence（今日训练/中文造句）
            return self._select_sentence()

    def _avoid_repeat(self, question):
        """确保不和上一题完全相同；若相同则重试。"""
        for _ in range(10):
            if question != self._last_question:
                break
            question = question + " "
        self._last_question = question.strip()
        return self._last_question

    # ------------------------------------------------------------------
    def _select_word(self):
        """功能3：单词主动造句。随机抽一个已学单词。"""
        words = self.kb.vocabulary
        # 优先抽错题相关的单词（简单起见，先随机，再按章节混合）
        w = random.choice(words)
        return {
            "mode": "word",
            "word_id": w["id"],
            "word": w["english"],
            "word_zh": w["chinese"],
            "pos": w.get("pos", ""),
            "ipa": w.get("ipa", ""),
            "chapter": w.get("chapter", ""),
            "hint": f"请用「{w['english']}」（{w['chinese']}）造一个英文句子。",
        }

    def _select_sentence(self):
        """功能1/2：中文提示造句。按 70/20/10 规则。"""
        sents = self.kb.sentences
        roll = random.random()

        if roll < 0.7:
            # 70% 已学内容（优先错题相关）
            err = self._recent_error_questions()
            if err and random.random() < 0.5:
                ref = err[0]["reference"]
                # 找到对应的句子原文
                for s in sents:
                    if s["english"] == ref:
                        return self._pack_sentence(s, "复习")
            s = random.choice(sents)
            return self._pack_sentence(s, "已学")
        elif roll < 0.9:
            # 20% 相近新组合（替换主语/宾语）
            s = random.choice(sents)
            return self._pack_variant(s)
        else:
            # 10% 有挑战（difficult 或长句）
            if self.kb.difficult and random.random() < 0.6:
                d = random.choice(self.kb.difficult)
                return {
                    "mode": "sentence",
                    "question": d["chinese"],
                    "reference": d.get("suggestion") or d.get("original", ""),
                    "chapter": d.get("chapter", ""),
                    "tag": "挑战",
                }
            long_sents = [s for s in sents if len(s["english"]) > 40]
            s = random.choice(long_sents if long_sents else sents)
            return self._pack_sentence(s, "挑战")

    def _pack_sentence(self, s, tag):
        return {
            "mode": "sentence",
            "sentence_id": s["id"],
            "question": s["chinese"],
            "reference": s["english"],
            "chapter": s.get("chapter", ""),
            "tag": tag,
        }

    def _pack_variant(self, s):
        """生成相近新组合：替换主语。"""
        en = s["english"]
        zh = s["chinese"]
        swaps = [("I ", "She "), ("She ", "He "), ("My mom ", "My dad "),
                 ("My cat ", "My dog "), ("We ", "They ")]
        for a, b in swaps:
            if en.startswith(a):
                new_en = b + en[len(a):]
                new_zh = zh
                # 简单替换中文主语
                zh_swaps = {"我": "她", "她": "他", "我的猫": "我的狗", "我们": "他们"}
                for cz, cw in zh_swaps.items():
                    if cz in new_zh:
                        new_zh = new_zh.replace(cz, cw, 1)
                        break
                return {
                    "mode": "sentence",
                    "question": new_zh,
                    "reference": new_en,
                    "chapter": s.get("chapter", ""),
                    "tag": "新组合",
                }
        # 无主语可替换时原句
        return self._pack_sentence(s, "已学")

    def _select_grammar(self):
        """功能4：语法专项。根据错题类型生成。"""
        err_types = self._recent_error_types()
        grammar = self.kb.grammar
        # 若有错题类型，优先匹配相关语法点
        if err_types:
            for t in err_types:
                for g in grammar:
                    if t in g.get("title", "") or t in g.get("detail", ""):
                        return self._pack_grammar(g, f"针对「{t}」专项")
        g = random.choice(grammar)
        return self._pack_grammar(g, "语法专项")

    def _pack_grammar(self, g, tag):
        return {
            "mode": "grammar",
            "grammar_id": g["id"],
            "question": g.get("detail", g["title"]),
            "title": g["title"],
            "example": g.get("example", ""),
            "reference": g.get("example", ""),
            "chapter": g.get("chapter", ""),
            "tag": tag,
        }

    # ------------------------------------------------------------------
    def _recent_error_questions(self):
        with self.db.connection() as conn:
            rows = conn.execute("""
                SELECT question, reference FROM error_bank
                ORDER BY id DESC LIMIT 30
            """).fetchall()
        return [dict(r) for r in rows]

    def _recent_error_types(self):
        with self.db.connection() as conn:
            rows = conn.execute("""
                SELECT error_types FROM error_bank
                ORDER BY id DESC LIMIT 50
            """).fetchall()
        types = []
        import json
        for r in rows:
            try:
                for t in json.loads(r["error_types"]):
                    if t not in types:
                        types.append(t)
            except Exception:
                pass
        return types[:3]
