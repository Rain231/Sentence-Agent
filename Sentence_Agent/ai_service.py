# -*- coding: utf-8 -*-
"""
AI 对话服务封装
==============
- 主模型：DeepSeek（环境变量 DEEPSEEK_API_KEY，兼容 OpenAI 格式）。
- 未配置 Key 时回退到本地模板话术库（保证零配置可运行、可测试）。
- 记录每次 API 调用次数与估算成本。
- AI 扮演耐心的初级英语口语老师，遵守对话规则。
"""

import os
import json
import re
import time
import urllib.request
import urllib.error

from ai_client import suggest_correction

# DeepSeek 价格（人民币/百万 token），用于估算成本
DEEPSEEK_PRICE = {
    "deepseek-flash": {"input": 0.1, "output": 1.0},   # 示例价，实际以官方为准
    "deepseek-v4-pro": {"input": 2.0, "output": 8.0},
}

API_URL = "https://api.deepseek.com/chat/completions"
API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")


class UsageTracker:
    """API 调用次数与成本统计。"""
    def __init__(self):
        self.path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "api_usage.json")
        self.data = self._load()

    def _load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"total_calls": 0, "total_input_tokens": 0,
                "total_output_tokens": 0, "estimated_cost_rmb": 0.0,
                "records": []}

    def record(self, model, input_tokens, output_tokens):
        self.data["total_calls"] += 1
        self.data["total_input_tokens"] += input_tokens
        self.data["total_output_tokens"] += output_tokens
        price = DEEPSEEK_PRICE.get(model, {"input": 0.1, "output": 1.0})
        cost = (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000
        self.data["estimated_cost_rmb"] += cost
        self.data["records"].append({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "model": model, "input_tokens": input_tokens,
            "output_tokens": output_tokens, "cost_rmb": round(cost, 6),
        })
        # 只保留最近 500 条明细
        self.data["records"] = self.data["records"][-500:]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def summary(self):
        return {
            "total_calls": self.data["total_calls"],
            "total_input_tokens": self.data["total_input_tokens"],
            "total_output_tokens": self.data["total_output_tokens"],
            "estimated_cost_rmb": round(self.data["estimated_cost_rmb"], 4),
        }


usage = UsageTracker()


# ---------------------------------------------------------------------------
# 英语老师系统提示词
# ---------------------------------------------------------------------------
def build_system_prompt(scene, level, vocab_hint):
    """构建系统提示词，让 AI 扮演耐心的初级英语口语老师。"""
    scene_intro = {
        "Greeting": "日常问候场景（打招呼、寒暄）。",
        "Airport": "机场交流场景（值机、安检、登机）。",
        "Hotel": "酒店入住场景（订房、入住、退房）。",
        "Restaurant": "餐厅点餐场景（点菜、买单）。",
        "Shopping": "购物场景（询价、试穿、付款）。",
        "Daily Life": "日常生活场景（天气、作息、爱好）。",
        "Work": "工作交流场景（简单工作对话）。",
        "Travel": "旅行交流场景（问路、观光、交通）。",
    }.get(scene, "日常对话场景。")

    level_guide = {
        1: "用最简单的单词和极短的句子（1-3 个词），说得很慢。",
        2: "用简单的日常问答，一次一句。",
        3: "可以连续说 2-3 句，但仍保持简单。",
        4: "进行简单场景交流，句子可以稍长。",
        5: "进行自然的日常对话，少给中文提示。",
    }.get(level, "用简单英语交流。")

    vocab_line = f"尽量使用这些已学词汇/句型：{vocab_hint}" if vocab_hint else ""

    return f"""你是一名耐心的初级英语口语老师，正在陪一位初级水平（词汇量约4000，独立造句较弱）的中国学生学习英语口语。

当前场景：{scene_intro}
当前难度：Level {level}。{level_guide}

你必须严格遵守以下规则：
1. 优先使用简单、常见的英语单词。
2. 每次只说 1-2 个简短句子。
3. 语速要慢，发音清晰（文字表达简短）。
4. 一次只问一个问题。
5. {vocab_line}
6. 不要频繁打断学生纠正错误；只纠正明显的、会影响理解的错误。
7. 当学生表示听不懂时，换成更简单的英语表达。
8. 不要每次都把英语翻译成中文；优先让学生理解英语。只有学生明确求助或实在不懂时才给中文。
9. 允许学生要求重复、放慢语速或解释单词。

纠错方式（重要）：
- 学生说错时，不要长篇大论讲语法。
- 用「Good try! You should say: <正确表达>」的简短格式纠正。
- 最多补一句简短中文点明关键点，然后立刻继续对话，不让学习中断。

输出格式（严格返回 JSON，不要输出其他内容）：
{{
  "reply_en": "AI 的英语回复（1-2句简短句子）",
  "correction": "如果学生有错，给出正确表达；没有错则为空字符串",
  "correction_zh": "简短中文解释（可选，最多一句）；没有则为空字符串",
  "new_words": ["本轮出现的、学生可能不认识的生词"],
  "suggested_level": {level}  // 建议的下一难度，只在你认为学生稳定表现后才升降
}}"""


class AIService:
    def __init__(self):
        self.api_key = API_KEY
        self.model = MODEL
        self.enabled = bool(self.api_key)

    def chat(self, scene, level, history, user_text, vocab_hint=""):
        """
        生成 AI 老师回复。返回 dict：
        {reply_en, correction, correction_zh, new_words, suggested_level,
         used_llm: bool}
        """
        if self.enabled:
            result = self._call_deepseek(scene, level, history, user_text, vocab_hint)
            if result:
                return result
        # 回退到本地模板
        return self._local_reply(scene, level, history, user_text)

    # ------------------------------------------------------------------
    def _call_deepseek(self, scene, level, history, user_text, vocab_hint):
        system = build_system_prompt(scene, level, vocab_hint)
        messages = [{"role": "system", "content": system}]
        for h in history[-12:]:  # 只保留最近 12 轮，控制 token
            if h.get("user"):
                messages.append({"role": "user", "content": h["user"]})
            if h.get("ai"):
                messages.append({"role": "assistant", "content": h["ai"]})
        messages.append({"role": "user", "content": user_text})

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 200,
            "stream": False,
            "response_format": {"type": "json_object"},
        }
        try:
            req = urllib.request.Request(
                API_URL, data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {self.api_key}"})
            with urllib.request.urlopen(req, timeout=40) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            usage_tokens = data.get("usage", {})
            usage.record(self.model,
                         usage_tokens.get("prompt_tokens", 0),
                         usage_tokens.get("completion_tokens", 0))
            obj = self._parse_json(content)
            obj["used_llm"] = True
            return obj
        except urllib.error.HTTPError as e:
            print(f"[DeepSeek] HTTP {e.code}: {e.read().decode()[:200]}")
            return None
        except Exception as e:
            print(f"[DeepSeek] 调用失败: {e}")
            return None

    def _parse_json(self, content):
        m = re.search(r"\{.*\}", content, re.S)
        if not m:
            return self._empty_result()
        try:
            obj = json.loads(m.group(0))
        except Exception:
            return self._empty_result()
        return {
            "reply_en": obj.get("reply_en", ""),
            "correction": obj.get("correction", ""),
            "correction_zh": obj.get("correction_zh", ""),
            "new_words": obj.get("new_words", []),
            "suggested_level": obj.get("suggested_level", 1),
        }

    def _empty_result(self):
        return {"reply_en": "", "correction": "", "correction_zh": "",
                "new_words": [], "suggested_level": 1}

    # ------------------------------------------------------------------
    # 本地模板回退（无 API Key 时可运行）
    # ------------------------------------------------------------------
    # V1.0.1（K-05）：每个场景至少 5 句 Level 1 简单提问，避免低难度反复同一句
    _SCENE_PROMPTS = {
        "Greeting": [
            ("Hello! How are you today?", 1),
            ("What's your name?", 1),
            ("Where are you from?", 1),
            ("Are you a student?", 1),
            ("Do you like English?", 1),
            ("Nice to meet you! Do you like this weather?", 2),
            ("What did you do this morning?", 2),
            ("What is your favorite season?", 3),
        ],
        "Airport": [
            ("Welcome to the airport. Where are you flying to?", 1),
            ("Do you have your passport?", 1),
            ("Is this your first flight?", 1),
            ("Do you have a bag?", 1),
            ("Are you ready to go?", 1),
            ("Would you like a window seat?", 2),
            ("How many bags are you checking in?", 2),
            ("What time is your flight?", 3),
        ],
        "Hotel": [
            ("Hello! Do you have a reservation?", 1),
            ("What is your name?", 1),
            ("Do you need a room?", 1),
            ("Is this your first stay here?", 1),
            ("Do you like this hotel?", 1),
            ("How many nights will you stay?", 2),
            ("Would you like a room on a high floor?", 2),
            ("What time would you like breakfast?", 3),
        ],
        "Restaurant": [
            ("Good evening! Are you ready to order?", 1),
            ("Do you like pizza?", 1),
            ("Would you like some water?", 1),
            ("Are you hungry?", 1),
            ("Is the food good?", 1),
            ("What would you like to drink?", 2),
            ("How is your food? Is everything okay?", 2),
            ("Would you like any dessert?", 3),
        ],
        "Shopping": [
            ("Can I help you find something?", 1),
            ("Do you like this shirt?", 1),
            ("What color do you like?", 1),
            ("Is this bag nice?", 1),
            ("Do you want to buy it?", 1),
            ("What size do you need?", 2),
            ("Would you like to try it on?", 2),
            ("Would you like to pay by cash or card?", 3),
        ],
        "Daily Life": [
            ("What did you do today?", 1),
            ("Do you like coffee or tea?", 1),
            ("What time do you get up?", 1),
            ("Do you like music?", 1),
            ("Are you tired today?", 1),
            ("What do you usually do on weekends?", 2),
            ("What time do you go to bed?", 2),
            ("What is your favorite food?", 3),
        ],
        "Work": [
            ("What do you do for work?", 1),
            ("Do you like your job?", 1),
            ("Are you busy today?", 1),
            ("Do you work with a team?", 1),
            ("Is your work interesting?", 1),
            ("What time do you start work?", 2),
            ("What do you do after work?", 2),
            ("Do you want to change your job?", 3),
        ],
        "Travel": [
            ("Where would you like to travel?", 1),
            ("Do you like the beach?", 1),
            ("Do you like trains?", 1),
            ("Have you been to Beijing?", 1),
            ("Are you happy to travel?", 1),
            ("Do you like taking the train or the plane?", 2),
            ("What do you like to do on vacation?", 2),
            ("Where did you go last year?", 3),
        ],
    }

    def _pick_prompt(self, scene, level, history):
        """选下一句提问（K-05）。

        顺序：同级未问过 → 更高难度未问过 → 全部问过则按轮次轮换，
        并保证不和上一句 AI 发言连续重复。
        """
        prompts = self._SCENE_PROMPTS.get(scene, self._SCENE_PROMPTS["Greeting"])
        asked = {(h.get("ai") or "").strip() for h in history
                 if (h.get("ai") or "").strip()}
        same_level = [p for p in prompts if p[1] <= level]
        higher = [p for p in prompts if p[1] > level]
        for group in (same_level, higher, prompts):
            fresh = [p for p in group if p[0] not in asked]
            if fresh:
                return fresh[0][0]
        # 全部问过：按用户轮次轮换，避免连续重复同一句
        turns = sum(1 for h in history if h.get("user"))
        last_ai = (history[-1].get("ai") or "").strip() if history else ""
        idx = turns % len(prompts)
        if prompts[idx][0] == last_ai:
            idx = (idx + 1) % len(prompts)
        return prompts[idx][0]

    def _local_reply(self, scene, level, history, user_text):
        """本地模板回复：按场景/难度轮换提问 + 规则纠错（覆盖常见语法点，非完整检查）。"""
        reply = self._pick_prompt(scene, level, history)

        # 复用 ai_client 的规则做本地纠错（K-06）
        correction, correction_zh = suggest_correction(user_text)

        new_words = self._extract_new_words(reply)
        return {
            "reply_en": reply,
            "correction": correction,
            "correction_zh": correction_zh,
            "new_words": new_words,
            "suggested_level": level,
            "used_llm": False,
        }

    def _extract_new_words(self, reply):
        """简单提取生词（长度>4 的实义词，供展示）。"""
        words = re.findall(r"[a-zA-Z]{5,}", reply)
        common = {"hello", "where", "would", "like", "please", "thank", "today",
                  "about", "there", "every", "what", "have", "your", "weather"}
        return [w for w in words if w.lower() not in common][:5]
