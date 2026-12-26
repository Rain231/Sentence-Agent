# -*- coding: utf-8 -*-
"""
知识库加载器
============
复用第一阶段 English_Agent/data 下的 JSON 数据，不重新建立知识库。
"""

import json
import os

# 第一阶段知识库根目录（相对本脚本向上两级的 English_Agent）
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DATA_DIR = os.path.join(_BASE, "English_Agent", "data")


class KnowledgeBase:
    def __init__(self, data_dir=None):
        self.data_dir = data_dir or KB_DATA_DIR
        self.vocabulary = []
        self.phrases = []
        self.sentences = []
        self.grammar = []
        self.difficult = []
        self._load()

    def _load(self):
        self.vocabulary = self._read("vocabulary.json")
        self.phrases = self._read("phrases.json")
        self.sentences = self._read("sentences.json")
        self.grammar = self._read("grammar.json")
        self.difficult = self._read("difficult.json")

    def _read(self, filename):
        path = os.path.join(self.data_dir, filename)
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data.get("items", [])

    def stats(self):
        return {
            "vocabulary": len(self.vocabulary),
            "phrases": len(self.phrases),
            "sentences": len(self.sentences),
            "grammar": len(self.grammar),
            "difficult": len(self.difficult),
        }

    def get_word(self, word_id=None):
        """获取单词；不指定则随机。"""
        import random
        if word_id:
            for w in self.vocabulary:
                if w["id"] == word_id:
                    return w
            return None
        return random.choice(self.vocabulary) if self.vocabulary else None

    def words_by_chapter(self, chapter):
        return [w for w in self.vocabulary if w.get("chapter") == chapter]


if __name__ == "__main__":
    kb = KnowledgeBase()
    print("知识库加载成功：", kb.stats())
    print("随机单词示例：", kb.get_word()["english"], "=", kb.get_word()["chinese"])
