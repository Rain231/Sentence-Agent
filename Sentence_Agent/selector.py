# -*- coding: utf-8 -*-
"""
选题引擎
========
按学习状态从本地题库构造五类候选，再按配置权重和规则评分选题：
- 错题复习 35%
- 已学内容巩固 25%
- 新句型学习 20%
- 句型迁移 15%
- 综合挑战 5%

权重只在 TRAINING_WEIGHTS 中配置。候选为空时，其权重按比例转移给其余可用类型。
"""

import copy
import json
import math
import random
import re
from collections import Counter, deque
from datetime import datetime, timedelta


class TopicSelector:
    RECENT_WINDOW = 10
    RECENT_HISTORY_LIMIT = 20
    NEW_MAX_ATTEMPTS = 1
    CHALLENGE_FRACTION = 0.20
    SCORE_TEMPERATURE = 25.0
    VALID_MODES = {"sentence", "word", "translation", "grammar"}

    TRAINING_ORDER = (
        "review",
        "consolidation",
        "new",
        "transfer",
        "challenge",
    )
    TRAINING_WEIGHTS = {
        "review": 0.35,
        "consolidation": 0.25,
        "new": 0.20,
        "transfer": 0.15,
        "challenge": 0.05,
    }
    TRAINING_LABELS = {
        "review": "错题复习",
        "consolidation": "已学巩固",
        "new": "新句型学习",
        "transfer": "句型迁移",
        "challenge": "综合挑战",
    }

    _SAFE_SUBJECT_SWAPS = (
        ("She ", "He ", "她", "他"),
        ("My mom ", "My dad ", "我妈妈", "我爸爸"),
        ("My cat ", "My dog ", "我的猫", "我的狗"),
        ("We ", "They ", "我们", "他们"),
    )
    _SAFE_I_TO_SHE_NEXT = {
        "will", "won't", "can", "could", "should", "must", "may", "might", "would",
    }
    _SAFE_I_PAST_FORMS = {
        "asked", "booked", "bought", "called", "came", "did", "drank", "finished",
        "found", "got", "had", "hoped", "liked", "made", "needed", "ordered",
        "paid", "reserved", "said", "saw", "spent", "started", "stayed", "told",
        "took", "visited", "walked", "wanted", "went", "worked",
    }
    _THIRD_PERSON_BASES = {
        "asks": "ask", "calls": "call", "closes": "close", "comes": "come",
        "does": "do", "drinks": "drink", "eats": "eat", "ends": "end",
        "gets": "get", "gives": "give", "goes": "go", "has": "have",
        "helps": "help", "knows": "know", "likes": "like", "lives": "live",
        "looks": "look", "makes": "make", "means": "mean", "needs": "need",
        "opens": "open", "passes": "pass", "plays": "play", "reads": "read",
        "says": "say", "sees": "see", "smells": "smell", "starts": "start",
        "studies": "study", "takes": "take", "tastes": "taste", "thinks": "think",
        "tries": "try", "uses": "use", "wants": "want", "watches": "watch",
        "works": "work", "writes": "write",
    }
    _SAFE_SCENE_SWAPS = (
        ("in the US", "in China", "在美国", "在中国"),
        ("Today is", "Tomorrow is", "今天是", "明天是"),
    )
    _CLAUSE_BREAKERS = re.compile(
        r"\b(?:and|but|because|although|though|so|when|if|which|that|who|while)\b",
        re.IGNORECASE,
    )
    _ENGLISH_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
    _CJK = re.compile(r"[\u3400-\u9fff]")

    def __init__(self, kb, db, now_func=None, rng=None):
        self.kb = kb
        self.db = db
        self._last_question = None
        self._recent_ids = deque(maxlen=self.RECENT_WINDOW)
        self._recent_chapters = deque(maxlen=self.RECENT_WINDOW)
        self._recent_results = deque(maxlen=self.RECENT_HISTORY_LIMIT)
        self._history_seeded = False
        self._now_func = now_func or datetime.now
        self._random = rng or random
        self.last_selection_meta = None

    # ------------------------------------------------------------------
    def select(self, mode="sentence"):
        """根据模式选择一道题。返回题目描述 dict。"""
        if mode not in self.VALID_MODES:
            return {
                "error": "mode 参数不合法（可选：sentence / word / translation / grammar）",
            }
        self._ensure_history_seed()
        if mode == "word":
            return self._select_word()
        if mode == "grammar":
            return self._select_grammar()
        return self._select_sentence()

    def get_last_selection_meta(self):
        """返回最近一次造句选题的调试元数据副本。"""
        return copy.deepcopy(self.last_selection_meta)

    def _item_id(self, item):
        return (
            item.get("sentence_id")
            or item.get("word_id")
            or item.get("grammar_id")
            or item.get("question")
            or ""
        )

    def _avoid_repeat(self, item):
        """判断候选题是否不在最近窗口内。"""
        key = self._item_id(item)
        return not key or key not in self._recent_ids

    def _record(self, item):
        key = self._item_id(item)
        if key:
            self._recent_ids.append(key)
        chapter = item.get("chapter")
        if chapter:
            self._recent_chapters.append(chapter)
        self._last_question = item.get("question")

    def _ensure_history_seed(self):
        """服务重启后，从最近训练记录尽力恢复去重、章节与准确率窗口。"""
        if self._history_seeded:
            return
        self._history_seeded = True
        try:
            records = self.db.get_records(limit=self.RECENT_HISTORY_LIMIT)
        except Exception:
            return
        for record in reversed(records or []):
            if record.get("mode") and record.get("mode") != "sentence":
                continue
            key, chapter = self._history_identity(record)
            if key and key not in self._recent_ids:
                self._recent_ids.append(key)
            if chapter:
                self._recent_chapters.append(chapter)
            if record.get("is_correct") is not None:
                self._recent_results.append(bool(record.get("is_correct")))

    def _history_identity(self, record):
        reference = (record.get("reference") or "").strip()
        question = (record.get("question") or "").strip()
        if not reference and not question:
            return None, ""
        ref_norm = self._normalize_text(reference)
        for sentence in self.kb.sentences:
            if ref_norm and self._normalize_text(sentence.get("english", "")) == ref_norm:
                return sentence.get("id"), sentence.get("chapter", "")
            if question and (sentence.get("chinese") or "").strip() == question:
                return sentence.get("id"), sentence.get("chapter", "")
        fallback = "history:" + (reference.lower() or question)
        return fallback, ""

    def _history_key(self, record):
        return self._history_identity(record)[0]

    def _pick_candidate(self, pool, fallback=None):
        """兼容第二阶段接口：从候选中选一题，优先避开最近窗口。"""
        fallback = fallback or []
        fresh = [item for item in pool if self._avoid_repeat(item)]
        if fresh:
            item = self._random.choice(fresh)
        else:
            fallback_fresh = [item for item in fallback if self._avoid_repeat(item)]
            if fallback_fresh:
                item = self._random.choice(fallback_fresh)
            else:
                item = self._random.choice(pool)
        self._record(item)
        return item

    # ------------------------------------------------------------------
    def _select_sentence(self):
        """功能1/2：从五类自适应候选中选择一道造句题。"""
        sentences = self.kb.sentences
        if not sentences:
            return {"error": "当前造句题库为空，暂时无法出题"}

        states = self._learning_states()
        state_by_sentence = {
            sentence["id"]: self._state_for_item(sentence, states)
            for sentence in sentences
        }
        pending_errors = self._pending_errors()
        review = self._build_review_candidates(
            pending_errors, sentences, state_by_sentence
        )

        assigned_main_ids = {
            item["sentence_id"]
            for item in review
            if item["sentence_id"] in state_by_sentence
        }

        challenge, challenge_info = self._build_challenge_candidates(
            sentences, state_by_sentence, assigned_main_ids, states
        )
        assigned_main_ids.update(
            item["sentence_id"]
            for item in challenge
            if item["sentence_id"] in state_by_sentence
        )

        transfer = self._build_transfer_candidates(
            sentences, state_by_sentence, assigned_main_ids, states
        )
        new_items, consolidation = self._build_main_pools(
            sentences, state_by_sentence, assigned_main_ids
        )

        candidates = {
            "review": review,
            "consolidation": consolidation,
            "new": new_items,
            "transfer": transfer,
            "challenge": challenge,
        }
        ignored = self._ignored_index()
        candidates = {
            key: [
                item for item in items
                if not self._is_ignored_candidate(item, ignored)
            ]
            for key, items in candidates.items()
        }
        training_type, effective_weights, transferred_from = self._choose_training_type(
            candidates
        )
        if training_type is None:
            return {"error": "当前造句题库为空，暂时无法出题"}

        context = {
            "now": self._now_func(),
            "target_difficulty": self._target_difficulty(),
            "recent_chapters": Counter(self._recent_chapters),
        }
        selected, score, reasons, dedup_fallback = self._choose_scored_candidate(
            candidates[training_type], training_type, context
        )
        self._record(selected)

        item_meta = selected.get("_meta", {})
        self.last_selection_meta = copy.deepcopy({
            "item_id": selected.get("sentence_id", ""),
            "training_type": training_type,
            "training_label": self.TRAINING_LABELS[training_type],
            "candidate_source": item_meta.get("candidate_source", ""),
            "score": score,
            "score_reasons": reasons,
            "dedup_fallback": dedup_fallback,
            "quota_transfer": bool(transferred_from),
            "quota_transferred_from": transferred_from,
            "configured_weights": dict(self.TRAINING_WEIGHTS),
            "effective_weights": effective_weights,
            "candidate_count": len(candidates[training_type]),
            "candidate_counts": {
                key: len(value) for key, value in candidates.items()
            },
            "challenge": challenge_info,
        })
        return self._public_item(selected)

    def _public_item(self, item):
        return {key: value for key, value in item.items() if not key.startswith("_")}

    def _ignored_index(self):
        getter = getattr(self.db, "get_ignored_items", None)
        if not getter:
            return {"keys": set(), "references": set(), "questions": set()}
        try:
            rows = getter() or []
        except Exception:
            rows = []
        return {
            "keys": {row.get("item_key") for row in rows if row.get("item_key")},
            "references": {
                self._normalize_text(row.get("reference"))
                for row in rows if row.get("reference")
            },
            "questions": {
                self._normalize_text(row.get("question"))
                for row in rows if row.get("question")
            },
        }

    def _is_ignored_candidate(self, item, ignored):
        item_id = item.get("sentence_id") or ""
        base_id = item_id.split(":variant:", 1)[0]
        if item_id in ignored["keys"] or base_id in ignored["keys"]:
            return True
        reference = self._normalize_text(item.get("reference"))
        if reference:
            return reference in ignored["references"]
        question = self._normalize_text(item.get("question"))
        return bool(question and question in ignored["questions"])

    def _with_meta(self, item, meta):
        packed = dict(item)
        packed["_meta"] = meta
        return packed

    def _pack_sentence(self, sentence, tag):
        return {
            "mode": "sentence",
            "sentence_id": sentence["id"],
            "question": sentence["chinese"],
            "reference": sentence["english"],
            "chapter": sentence.get("chapter", ""),
            "tag": tag,
        }

    # ------------------------------------------------------------------
    # 学习状态与候选集
    # ------------------------------------------------------------------
    def _learning_states(self):
        getter = getattr(self.db, "get_learning_states", None)
        if not getter:
            return {}
        try:
            return getter(mode="sentence") or {}
        except TypeError:
            try:
                return getter() or {}
            except Exception:
                return {}
        except Exception:
            return {}

    def _make_item_key(self, sentence, include_id=True):
        maker = getattr(self.db, "make_item_key", None)
        item_id = sentence.get("id") or sentence.get("sentence_id")
        if maker:
            try:
                return maker(
                    mode="sentence",
                    item_id=item_id if include_id else None,
                    reference=sentence.get("english") or sentence.get("reference") or "",
                    question=sentence.get("chinese") or sentence.get("question") or "",
                )
            except Exception:
                pass
        if include_id and item_id:
            return item_id
        text = (
            sentence.get("english")
            or sentence.get("reference")
            or sentence.get("chinese")
            or sentence.get("question")
            or ""
        )
        return "text:" + self._normalize_text(text)

    def _state_for_item(self, item, states):
        keys = {
            self._make_item_key(item, include_id=True),
            self._make_item_key(item, include_id=False),
        }
        if item.get("id"):
            keys.add(item["id"])
        if item.get("sentence_id"):
            keys.add(item["sentence_id"])
        matches = [states[key] for key in keys if key in states]
        return self._merge_states(matches)

    def _merge_states(self, rows):
        if not rows:
            return {}
        ordered = sorted(
            rows,
            key=lambda row: row.get("last_attempt_at") or "",
        )
        merged = {
            "attempt_count": sum(int(row.get("attempt_count") or 0) for row in rows),
            "correct_count": sum(int(row.get("correct_count") or 0) for row in rows),
            "hint_used_count": sum(int(row.get("hint_used_count") or 0) for row in rows),
            "consecutive_correct": int(ordered[-1].get("consecutive_correct") or 0),
            "last_result": ordered[-1].get("last_result") or "",
            "last_hint_used": int(ordered[-1].get("last_hint_used") or 0),
            "last_attempt_at": ordered[-1].get("last_attempt_at") or "",
            "mastered": 1 if any(int(row.get("mastered") or 0) for row in rows) else 0,
            "manual_mastered": 1 if any(
                int(row.get("manual_mastered") or 0) for row in rows
            ) else 0,
        }
        merged["status"] = self._derive_status(merged)
        return merged

    def _derive_status(self, state):
        if not state or int(state.get("attempt_count") or 0) <= 0:
            return "unseen"
        if int(state.get("manual_mastered") or 0) == 1:
            return "mastered"
        if state.get("last_result") == "wrong":
            return "review"
        if int(state.get("mastered") or 0) == 1:
            interval = 14
            config = getattr(self.db, "STATE_CONFIG", None)
            if isinstance(config, dict):
                interval = int(config.get("review_interval_days", interval))
            last_at = self._parse_datetime(state.get("last_attempt_at"))
            if last_at and interval and self._now_func() - last_at >= timedelta(days=interval):
                return "review"
            return "mastered"
        if state.get("last_result") == "correct":
            return "learning"
        return "learned"

    def _parse_datetime(self, value):
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value)[:19])
        except (TypeError, ValueError):
            return None

    def _pending_errors(self):
        getter = getattr(self.db, "get_error_bank", None)
        if not getter:
            return []
        try:
            rows = getter(limit=100) or []
        except Exception:
            return []
        return [
            row for row in rows
            if isinstance(row, dict) and int(row.get("mastered") or 0) != 1
        ]

    def _build_review_candidates(self, pending_errors, sentences, state_by_sentence):
        sentence_by_ref = {
            self._normalize_text(sentence.get("english", "")): sentence
            for sentence in sentences
        }
        groups = {}
        for row in pending_errors:
            reference = self._normalize_text(row.get("reference") or row.get("correct_answer") or "")
            question = (row.get("question") or "").strip()
            key = reference or question or f"id:{row.get('id', '')}"
            groups.setdefault(key, []).append(row)

        review = []
        seen_ids = set()
        for rows in groups.values():
            latest = rows[0]
            reference = latest.get("reference") or latest.get("correct_answer") or ""
            question = (latest.get("question") or "").strip()
            sentence = sentence_by_ref.get(self._normalize_text(reference))
            state = state_by_sentence.get(sentence["id"], {}) if sentence else {}
            if int(state.get("manual_mastered") or 0) == 1:
                continue

            if sentence:
                packed = self._pack_sentence(sentence, self.TRAINING_LABELS["review"])
                item_id = sentence["id"]
                source = "error_bank"
            else:
                if not reference or not question:
                    continue
                item_id = f"review:{latest.get('id', len(review))}"
                packed = {
                    "mode": "sentence",
                    "sentence_id": item_id,
                    "question": question,
                    "reference": reference,
                    "chapter": latest.get("chapter", ""),
                    "tag": self.TRAINING_LABELS["review"],
                }
                source = "error_bank_unmatched"

            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            error_types = []
            for row in rows:
                value = row.get("error_types")
                if isinstance(value, str):
                    try:
                        value = json.loads(value or "[]")
                    except Exception:
                        value = []
                if isinstance(value, list):
                    for error_type in value:
                        if error_type and error_type not in error_types:
                            error_types.append(error_type)
            review.append(self._with_meta(packed, {
                "item_key": item_id,
                "candidate_source": source,
                "pending_error_count": len(rows),
                "last_error_at": latest.get("date") or "",
                "error_types": error_types,
                "state": state,
                "complexity": self._complexity(sentence) if sentence else 0.65,
            }))

        for sentence in sentences:
            item_id = sentence["id"]
            if item_id in seen_ids:
                continue
            state = state_by_sentence.get(item_id, {})
            if state.get("status") != "review" or int(state.get("manual_mastered") or 0) == 1:
                continue
            packed = self._pack_sentence(sentence, self.TRAINING_LABELS["review"])
            review.append(self._with_meta(packed, {
                "item_key": item_id,
                "candidate_source": "learning_state_review",
                "pending_error_count": 0,
                "last_error_at": state.get("last_attempt_at") or "",
                "state": state,
                "complexity": self._complexity(sentence),
            }))
            seen_ids.add(item_id)
        return review

    def _build_challenge_candidates(
        self, sentences, state_by_sentence, assigned_ids, states=None
    ):
        states = states if states is not None else self._learning_states()
        difficult = []
        rejected = 0
        for raw in self.kb.difficult or []:
            question = (raw.get("chinese") or raw.get("title") or "").strip()
            reference = (raw.get("suggestion") or raw.get("original") or "").strip()
            if not self._valid_difficult_sentence(question, reference):
                rejected += 1
                continue
            item_id = f"difficult:{raw.get('id', len(difficult))}"
            packed = {
                "mode": "sentence",
                "sentence_id": item_id,
                "question": question,
                "reference": reference,
                "chapter": raw.get("chapter", ""),
                "tag": self.TRAINING_LABELS["challenge"],
            }
            state = self._state_for_item({
                "id": item_id,
                "english": reference,
                "chinese": question,
            }, states)
            difficult.append(self._with_meta(packed, {
                "item_key": item_id,
                "candidate_source": "difficult_json",
                "state": state,
                "complexity": 0.8,
            }))

        if difficult:
            return difficult, {
                "source": "difficult_json",
                "fallback_used": False,
                "difficult_valid": len(difficult),
                "difficult_rejected": rejected,
            }

        available = [
            sentence for sentence in sentences
            if sentence["id"] not in assigned_ids
        ]
        if not available:
            return [], {
                "source": "",
                "fallback_used": True,
                "difficult_valid": 0,
                "difficult_rejected": rejected,
            }
        ranked = sorted(
            available,
            key=lambda sentence: (-self._complexity(sentence), sentence["id"]),
        )
        take = max(1, math.ceil(len(ranked) * self.CHALLENGE_FRACTION))
        chosen = ranked[:take]
        items = []
        for sentence in chosen:
            packed = self._pack_sentence(sentence, self.TRAINING_LABELS["challenge"])
            items.append(self._with_meta(packed, {
                "item_key": sentence["id"],
                "candidate_source": "sentence_complexity_fallback",
                "state": state_by_sentence.get(sentence["id"], {}),
                "complexity": self._complexity(sentence),
            }))
        return items, {
            "source": "sentence_complexity_fallback",
            "fallback_used": True,
            "difficult_valid": 0,
            "difficult_rejected": rejected,
        }

    def _build_transfer_candidates(
        self, sentences, state_by_sentence, assigned_ids, states=None
    ):
        states = states if states is not None else self._learning_states()
        learned = []
        fallback = []
        for sentence in sentences:
            if sentence["id"] in assigned_ids:
                continue
            state = state_by_sentence.get(sentence["id"], {})
            if int(state.get("manual_mastered") or 0) == 1:
                continue
            for variant, rule in self._variant_candidates(sentence):
                meta = {
                    "item_key": variant["sentence_id"],
                    "candidate_source": f"safe_variant:{rule}",
                    "state": self._state_for_item(variant, states),
                    "source_state": state,
                    "source_attempts": int(state.get("attempt_count") or 0),
                    "complexity": self._complexity_from_text(variant["reference"]),
                }
                candidate = self._with_meta(variant, meta)
                fallback.append(candidate)
                if int(state.get("attempt_count") or 0) >= 1:
                    learned.append(candidate)
        return learned or fallback

    def _build_main_pools(self, sentences, state_by_sentence, assigned_ids):
        new_items = []
        consolidation = []
        for sentence in sentences:
            if sentence["id"] in assigned_ids:
                continue
            state = state_by_sentence.get(sentence["id"], {})
            attempts = int(state.get("attempt_count") or 0)
            mastered = int(state.get("mastered") or 0) == 1
            if attempts <= self.NEW_MAX_ATTEMPTS and not mastered:
                training_type = "new"
                source = "sentence_unseen" if attempts == 0 else "sentence_low_history"
                target = new_items
            else:
                training_type = "consolidation"
                source = "sentence_learning_state"
                target = consolidation
            packed = self._pack_sentence(
                sentence, self.TRAINING_LABELS[training_type]
            )
            target.append(self._with_meta(packed, {
                "item_key": sentence["id"],
                "candidate_source": source,
                "state": state,
                "complexity": self._complexity(sentence),
            }))
        return new_items, consolidation

    # ------------------------------------------------------------------
    # 权重、评分与抽样
    # ------------------------------------------------------------------
    def _choose_training_type(self, candidates):
        available = [
            key for key in self.TRAINING_ORDER
            if candidates.get(key)
        ]
        if not available:
            return None, {}, []
        configured_total = sum(
            max(0.0, float(self.TRAINING_WEIGHTS[key])) for key in available
        )
        if configured_total <= 0:
            configured_total = float(len(available))
            raw_weights = {key: 1.0 for key in available}
        else:
            raw_weights = {
                key: max(0.0, float(self.TRAINING_WEIGHTS[key]))
                for key in available
            }
        effective = {
            key: raw_weights[key] / configured_total
            for key in available
        }
        transferred = [
            key for key in self.TRAINING_ORDER
            if not candidates.get(key)
            and float(self.TRAINING_WEIGHTS.get(key, 0)) > 0
        ]
        roll = self._random.random() * configured_total
        cumulative = 0.0
        selected = available[-1]
        for key in available:
            cumulative += raw_weights[key]
            if roll <= cumulative:
                selected = key
                break
        return selected, effective, transferred

    def _choose_scored_candidate(self, pool, training_type, context):
        fresh = [item for item in pool if self._avoid_repeat(item)]
        dedup_fallback = not bool(fresh)
        candidates = fresh or pool
        scored = [
            (item, *self._score_candidate(item, training_type, context))
            for item in candidates
        ]
        top = max(score for _, score, _ in scored)
        weights = [
            math.exp((score - top) / self.SCORE_TEMPERATURE)
            for _, score, _ in scored
        ]
        selected, score, reasons = self._random.choices(scored, weights=weights, k=1)[0]
        return selected, score, reasons, dedup_fallback

    def _score_candidate(self, item, training_type, context):
        meta = item.get("_meta", {})
        state = meta.get("state") or {}
        reasons = []
        score = 0.0

        def add(factor, points):
            nonlocal score
            if not points:
                return
            rounded = round(float(points), 2)
            score += rounded
            reasons.append({"factor": factor, "points": rounded})

        pending_count = int(meta.get("pending_error_count") or 0)
        if pending_count or state.get("last_result") == "wrong":
            add("recent_wrong", 40)
        if pending_count:
            add("error_frequency", min(15, pending_count * 5))

        last_at = self._parse_datetime(
            state.get("last_attempt_at") or meta.get("last_error_at")
        )
        if last_at:
            days = max(0.0, (context["now"] - last_at).total_seconds() / 86400.0)
            add("days_since_practice", min(20.0, days * 1.5))
        elif training_type in {"review", "new"}:
            add("no_practice_timestamp", 6)

        attempts = int(state.get("attempt_count") or 0)
        correct = int(state.get("correct_count") or 0)
        if attempts > 0:
            accuracy = max(0.0, min(1.0, correct / attempts))
            add("historical_accuracy", (1.0 - accuracy) * 20.0)
            hint_ratio = int(state.get("hint_used_count") or 0) / attempts
            if state.get("last_hint_used") or hint_ratio > 0:
                add("hint_used", 12)
        elif state.get("last_hint_used"):
            add("hint_used", 12)

        status = state.get("status") or ""
        if status == "mastered":
            add("mastered_penalty", -25)
        elif status == "review" and not int(state.get("mastered") or 0):
            add("unmastered_review", 10)

        item_id = item.get("sentence_id") or ""
        base_id = meta.get("base_sentence_id") or item_id.split(":variant:", 1)[0]
        if item_id in self._recent_ids or base_id in self._recent_ids:
            add("recent_penalty", -60)

        complexity = float(meta.get("complexity") or 0.0)
        target = float(context["target_difficulty"])
        if training_type == "challenge":
            target = min(1.0, target + 0.25)
        add("difficulty_fit", max(0.0, 1.0 - abs(complexity - target)) * 10.0)

        chapter = item.get("chapter") or ""
        if chapter:
            chapter_count = context["recent_chapters"].get(chapter, 0)
            if chapter_count == 0:
                add("chapter_balance", 6)
            else:
                add("chapter_concentration", -6 * chapter_count)

        if training_type == "challenge":
            add("challenge_complexity", complexity * 15.0)
        elif training_type == "transfer":
            add(
                "transfer_source_familiarity",
                min(10.0, int(meta.get("source_attempts") or 0) * 3.0),
            )
        elif training_type == "new":
            add(
                "new_item_observation",
                max(0, self.NEW_MAX_ATTEMPTS + 1 - attempts) * 3.0,
            )

        reasons.sort(key=lambda reason: -abs(reason["points"]))
        return round(score, 2), reasons

    def _target_difficulty(self):
        if not self._recent_results:
            return 0.5
        accuracy = sum(1 for result in self._recent_results if result) / len(self._recent_results)
        return round(0.2 + 0.6 * accuracy, 3)

    # ------------------------------------------------------------------
    # 安全迁移与挑战校验
    # ------------------------------------------------------------------
    def _safe_variant(self, sentence):
        """兼容第二阶段接口：只执行主语替换，无法安全变换时返回 None。"""
        return self._subject_variant(sentence)

    def _variant_candidates(self, sentence):
        variants = []
        subject = self._subject_variant(sentence)
        if subject:
            variants.append((subject, "subject"))

        variants.extend(self._scene_variants(sentence))

        polarity = self._be_polarity_variant(sentence)
        if polarity:
            variants.append(polarity)

        question = self._yes_no_variant(sentence)
        if question:
            variants.append(question)

        unique = []
        seen = set()
        for item, rule in variants:
            if item["sentence_id"] in seen:
                continue
            seen.add(item["sentence_id"])
            unique.append((item, rule))
        return unique

    def _subject_variant(self, sentence):
        en = (sentence.get("english") or "").strip()
        zh = (sentence.get("chinese") or "").strip()
        if not en or not zh:
            return None
        sid = sentence.get("id", "")

        for prefix, replacement, zh_from, zh_to in self._SAFE_SUBJECT_SWAPS:
            if en.startswith(prefix) and zh_from in zh:
                rest = en[len(prefix):]
                if not self._subject_context_safe(rest, prefix.strip()):
                    continue
                new_en = replacement + rest
                new_zh = zh.replace(zh_from, zh_to)
                return self._pack_sentence({
                    **sentence,
                    "id": f"{sid}:variant:{replacement.strip()}",
                    "english": new_en,
                    "chinese": new_zh,
                }, self.TRAINING_LABELS["transfer"])

        if en.startswith("I am ") and "我" in zh:
            rest = en[len("I am "):]
            if not self._subject_context_safe(rest, "I"):
                return None
            return self._pack_sentence({
                **sentence,
                "id": f"{sid}:variant:She",
                "english": "She is " + rest,
                "chinese": zh.replace("我", "她"),
            }, self.TRAINING_LABELS["transfer"])

        if en.startswith("I ") and "我" in zh:
            rest = en[len("I "):].lstrip()
            first_token = re.split(r"\W+", rest, 1)[0].lower()
            if (
                first_token in self._SAFE_I_TO_SHE_NEXT
                or first_token in self._SAFE_I_PAST_FORMS
            ) and self._subject_context_safe(rest, "I"):
                return self._pack_sentence({
                    **sentence,
                    "id": f"{sid}:variant:She",
                    "english": "She " + rest,
                    "chinese": zh.replace("我", "她"),
                }, self.TRAINING_LABELS["transfer"])
        return None

    def _subject_context_safe(self, rest, original_subject):
        if not rest or not self._simple_declarative_text(rest):
            return False
        lowered = rest.lower()
        unsafe_pronouns = {
            "I": r"\b(?:i|i'm|i've|i'd|i'll|me|my|mine|myself)\b",
            "She": r"\b(?:she|her|hers|herself|she's|she'd|she'll)\b",
            "He": r"\b(?:he|him|his|himself|he's|he'd|he'll)\b",
            "We": r"\b(?:we|us|our|ours|ourselves|we're|we've|we'd|we'll)\b",
            "They": r"\b(?:they|them|their|theirs|themselves|they're|they've|they'd|they'll)\b",
            "My mom": r"\b(?:she|her|hers|herself|she's|she'd|she'll)\b",
            "My cat": r"\b(?:it|its|itself|it's|it'd|it'll)\b",
        }
        pattern = unsafe_pronouns.get(original_subject)
        if pattern and re.search(pattern, lowered):
            return False
        return True

    def _simple_declarative_text(self, text):
        value = (text or "").strip()
        if not value.endswith("."):
            return False
        if value.count(".") != 1:
            return False
        if any(mark in value for mark in (",", ";", ":", "?", "!")):
            return False
        return not bool(self._CLAUSE_BREAKERS.search(value))

    def _scene_variants(self, sentence):
        en = (sentence.get("english") or "").strip()
        zh = (sentence.get("chinese") or "").strip()
        sid = sentence.get("id", "")
        variants = []
        if not en or not zh:
            return variants
        for index, (en_from, en_to, zh_from, zh_to) in enumerate(self._SAFE_SCENE_SWAPS):
            if not self._simple_declarative(en, zh):
                continue
            pattern = re.compile(
                r"(?<![A-Za-z])" + re.escape(en_from) + r"(?![A-Za-z])"
            )
            if len(pattern.findall(en)) != 1 or zh.count(zh_from) != 1:
                continue
            new_en = pattern.sub(en_to, en, count=1)
            new_zh = zh.replace(zh_from, zh_to, 1)
            variants.append((
                self._pack_sentence({
                    **sentence,
                    "id": f"{sid}:variant:scene:{index}",
                    "english": new_en,
                    "chinese": new_zh,
                }, self.TRAINING_LABELS["transfer"]),
                f"scene:{en_from}->{en_to}",
            ))
        return variants

    def _be_polarity_variant(self, sentence):
        en = (sentence.get("english") or "").strip()
        zh = (sentence.get("chinese") or "").strip()
        if not self._simple_declarative(en, zh):
            return None
        sid = sentence.get("id", "")

        negative = re.fullmatch(
            r"(I am|You are|He is|She is|It is|We are|They are) not (.+)\.", en
        )
        if negative:
            if zh.count("不是") == 1:
                new_zh = zh.replace("不是", "是", 1)
            elif zh.count("不在") == 1:
                new_zh = zh.replace("不在", "在", 1)
            else:
                return None
            return (
                self._pack_sentence({
                    **sentence,
                    "id": f"{sid}:variant:be-positive",
                    "english": f"{negative.group(1)} {negative.group(2)}.",
                    "chinese": new_zh,
                }, self.TRAINING_LABELS["transfer"]),
                "be:negative->affirmative",
            )

        affirmative = re.fullmatch(
            r"(I am|You are|He is|She is|It is|We are|They are) (.+)\.", en
        )
        if not affirmative:
            return None
        rest = affirmative.group(2)
        if rest.startswith("not ") or "n't" in rest.lower():
            return None
        if zh.count("是") == 1 and "不是" not in zh:
            new_zh = zh.replace("是", "不是", 1)
        elif zh.count("在") == 1 and "不在" not in zh:
            new_zh = zh.replace("在", "不在", 1)
        else:
            return None
        return (
            self._pack_sentence({
                **sentence,
                "id": f"{sid}:variant:be-negative",
                "english": f"{affirmative.group(1)} not {rest}.",
                "chinese": new_zh,
            }, self.TRAINING_LABELS["transfer"]),
            "be:affirmative->negative",
        )

    def _yes_no_variant(self, sentence):
        en = (sentence.get("english") or "").strip()
        zh = (sentence.get("chinese") or "").strip()
        if not self._simple_declarative(en, zh):
            return None
        sid = sentence.get("id", "")
        new_zh = zh[:-1] + "吗？" if zh.endswith("。") else ""
        if not new_zh or "吗" in zh:
            return None

        be_match = re.fullmatch(
            r"(You are|He is|She is|It is|We are|They are) (.+)\.", en
        )
        if be_match:
            subject, be = be_match.group(1).split(" ", 1)
            rest = be_match.group(2)
            return (
                self._pack_sentence({
                    **sentence,
                    "id": f"{sid}:variant:yesno",
                    "english": f"{be.capitalize()} {subject.lower()} {rest}?",
                    "chinese": new_zh,
                }, self.TRAINING_LABELS["transfer"]),
                "yes_no:be",
            )

        third = re.fullmatch(r"(He|She|It) ([a-z]+) (.+)\.", en)
        if third:
            base = self._third_person_base(third.group(2))
            if not base:
                return None
            return (
                self._pack_sentence({
                    **sentence,
                    "id": f"{sid}:variant:yesno",
                    "english": (
                        f"Does {third.group(1).lower()} {base} {third.group(3)}?"
                    ),
                    "chinese": new_zh,
                }, self.TRAINING_LABELS["transfer"]),
                "yes_no:does",
            )

        plural = re.fullmatch(r"(You|We|They) ([a-z]+) (.+)\.", en)
        if plural:
            verb = plural.group(2)
            if verb in {
                "am", "is", "are", "was", "were", "do", "does", "did",
                "can", "could", "will", "would", "should", "must", "may", "might",
            } or verb.endswith("s"):
                return None
            return (
                self._pack_sentence({
                    **sentence,
                    "id": f"{sid}:variant:yesno",
                    "english": (
                        f"Do {plural.group(1).lower()} {verb} {plural.group(3)}?"
                    ),
                    "chinese": new_zh,
                }, self.TRAINING_LABELS["transfer"]),
                "yes_no:do",
            )
        return None

    def _third_person_base(self, verb):
        return self._THIRD_PERSON_BASES.get(verb)

    def _simple_declarative(self, en, zh):
        if not en.endswith(".") or not zh.endswith("。"):
            return False
        if en.count(".") != 1 or zh.count("。") != 1:
            return False
        if any(mark in en for mark in (",", ";", ":", "?", "!")):
            return False
        if self._CLAUSE_BREAKERS.search(en):
            return False
        return True

    def _valid_difficult_sentence(self, question, reference):
        if not question or not reference or self._CJK.search(reference):
            return False
        words = self._ENGLISH_WORD.findall(reference)
        if len(words) < 3:
            return False
        non_space = [char for char in reference if not char.isspace()]
        if not non_space:
            return False
        english_chars = sum(
            1 for char in non_space
            if char.isalpha() or char in "'.,!?-"
        )
        if english_chars / len(non_space) < 0.85:
            return False
        first = reference.lstrip()[:1]
        return first.isupper() or first in {'"', "'"}

    def _complexity(self, sentence):
        difficulty = sentence.get("difficulty")
        if isinstance(difficulty, (int, float)) and difficulty > 0:
            return max(0.0, min(1.0, float(difficulty) / 5.0))
        return self._complexity_from_text(sentence.get("english") or "")

    def _complexity_from_text(self, text):
        words = self._ENGLISH_WORD.findall(text or "")
        if not words:
            return 0.0
        length_score = min(1.0, len(words) / 25.0)
        clause_hits = len(re.findall(
            r"\b(?:because|although|though|if|when|which|that|who|while|before|after)\b",
            text,
            re.IGNORECASE,
        ))
        punctuation_score = min(1.0, len(re.findall(r"[,;:]", text)) / 3.0)
        clause_score = min(1.0, (clause_hits + punctuation_score) / 3.0)
        long_word_ratio = sum(1 for word in words if len(word) >= 7) / len(words)
        lexical_score = min(1.0, long_word_ratio / 0.35)
        return round(
            length_score * 0.45 + clause_score * 0.35 + lexical_score * 0.20,
            4,
        )

    # ------------------------------------------------------------------
    # 兼容旧调用
    # ------------------------------------------------------------------
    def _pack_variant(self, sentence):
        """兼容旧私有方法：有安全迁移题时返回第一道，否则回退原句。"""
        variants = self._variant_candidates(sentence)
        if variants:
            return variants[0][0]
        return self._pack_sentence(sentence, "已学")

    def _challenge_candidates(self, sentences):
        """兼容旧接口：优先有效 difficult，主库复杂句作为回退。"""
        difficult, _ = self._build_challenge_candidates(
            sentences, {}, set()
        )
        if difficult:
            difficult = [self._public_item(item) for item in difficult]
        ranked = sorted(
            sentences,
            key=lambda sentence: (-self._complexity(sentence), sentence["id"]),
        )
        take = max(1, math.ceil(len(ranked) * self.CHALLENGE_FRACTION)) if ranked else 0
        long_items = [
            self._pack_sentence(sentence, "挑战")
            for sentence in ranked[:take]
        ]
        if difficult:
            return difficult, long_items
        return long_items, []

    def _recent_error_questions(self):
        """返回待复习错题对应的题库句子；已掌握记录会被过滤。"""
        sentences = self.kb.sentences
        states = self._learning_states()
        state_by_sentence = {
            sentence["id"]: self._state_for_item(sentence, states)
            for sentence in sentences
        }
        review = self._build_review_candidates(
            self._pending_errors(), sentences, state_by_sentence
        )
        ignored = self._ignored_index()
        return [
            self._public_item(item)
            for item in review
            if not item["sentence_id"].startswith("review:")
            and item["sentence_id"] not in {"", None}
            and not self._is_ignored_candidate(item, ignored)
        ]

    def _recent_error_types(self):
        rows = self._pending_errors()
        types = []
        for row in rows[:50]:
            value = row.get("error_types")
            if isinstance(value, str):
                try:
                    value = json.loads(value or "[]")
                except Exception:
                    value = []
            if not isinstance(value, list):
                continue
            for error_type in value:
                if error_type and error_type not in types:
                    types.append(error_type)
        return types[:3]

    # ------------------------------------------------------------------
    # 单词与语法模式保持原行为
    # ------------------------------------------------------------------
    def _select_word(self):
        """功能3：单词主动造句。随机抽一个已学单词。"""
        words = self.kb.vocabulary
        if not words:
            return {"error": "词汇题库为空，暂时无法出题"}
        word = self._random.choice(words)
        return {
            "mode": "word",
            "word_id": word["id"],
            "word": word["english"],
            "word_zh": word["chinese"],
            "pos": word.get("pos", ""),
            "ipa": word.get("ipa", ""),
            "chapter": word.get("chapter", ""),
            "hint": f"请用「{word['english']}」（{word['chinese']}）造一个英文句子。",
        }

    def _select_grammar(self):
        """功能4：语法专项。根据错题类型生成。"""
        error_types = self._recent_error_types()
        grammar = self.kb.grammar
        if not grammar:
            return {"error": "语法题库为空，暂时无法出题"}
        if error_types:
            for error_type in error_types:
                for item in grammar:
                    if (
                        error_type in item.get("title", "")
                        or error_type in item.get("detail", "")
                    ):
                        return self._pack_grammar(item, f"针对「{error_type}」专项")
        item = self._random.choice(grammar)
        return self._pack_grammar(item, "语法专项")

    def _pack_grammar(self, grammar, tag):
        return {
            "mode": "grammar",
            "grammar_id": grammar["id"],
            "question": grammar.get("detail", grammar["title"]),
            "title": grammar["title"],
            "example": grammar.get("example", ""),
            "reference": grammar.get("example", ""),
            "chapter": grammar.get("chapter", ""),
            "tag": tag,
        }

    def _normalize_text(self, value):
        return " ".join((value or "").strip().lower().split())
