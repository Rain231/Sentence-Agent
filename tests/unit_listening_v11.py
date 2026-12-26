# -*- coding: utf-8 -*-
"""
Listening Agent V1.0 单元测试（临时副本，绝不触碰真实 study.db / 知识库）。

覆盖：
  LU-01..LU-11 比对规则：五类标签精确文案、大小写/标点忽略、漏写、多写、
               拼写错误（规则判断）、疑似听错（启发式判断）、缩写/数字等价、
               混合答案自洽（counts 词数守恒、score 公式、is_perfect）
  LU-12 题库结构：30 句，弱读/连读/重音各 10 句，id/text 唯一，字段完整
  LU-13 组卷：5 句、不返回原文、focus 校验、review 无错题时回退新题且带提示
  LU-14 音频缓存：生成 wav、缓存命中、cleanup_audio 不误删 listening/、
               cleanup_listening_cache 跳过正在生成的文件、TTL 与容量上限清理
  LU-15 数据库：listening_records / listening_mistakes 表存在；写入 + 错题 upsert；
               错题原子性回滚（事务异常后不残留半条记录）

用法：python3 tests/unit_listening_v11.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import regression_v101 as R  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")
CASES = []


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:700]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="ea_unit_listening_")
    proc_env_backup = {}
    try:
        R.copy_tree(tmp)
        sa = os.path.join(tmp, "Sentence_Agent")
        audio_dir = os.path.join(sa, "audio")
        os.makedirs(audio_dir, exist_ok=True)
        os.environ["TTS_AUDIO_DIR"] = audio_dir
        os.chdir(sa)
        sys.path.insert(0, sa)
        # 确保从临时副本导入（模块 __file__ 指向 /tmp 副本，DB 路径不会指向真实目录）
        import listening_service as ls
        import database as db
        import voice_service as vs
        import coach_data as cd
        import coach_service as cs

        assert os.path.realpath(db._DB_PATH).startswith(os.path.realpath(tmp)), db._DB_PATH
        assert os.path.realpath(ls._DEFAULT_DATA_PATH).startswith(os.path.realpath(tmp)), \
            ls._DEFAULT_DATA_PATH

        # ---------- LU-01..LU-11 比对规则 ----------
        labels = ls.TYPE_LABELS
        expect_labels = {
            "ok": "正确",
            "spelling": "拼写错误（规则判断）",
            "wrong": "疑似听错（启发式判断）",
            "missing": "漏写",
            "extra": "多写",
        }
        check("LU-01", "五类标签文案精确（不含'语音识别'字样）",
              labels == expect_labels and "识别" not in json.dumps(labels, ensure_ascii=False),
              labels)

        r = ls.compare_text("I want to go to the store.", "i want to go to the store")
        check("LU-02", "大小写/句号忽略，全对 100 分",
              r["is_perfect"] and r["score"] == 100 and r["counts"] == {
                  "ok": 7, "missing": 0, "wrong": 0, "spelling": 0, "extra": 0},
              r["counts"])

        r = ls.compare_text("I want to go to the store.", "i want to go the store.")
        items = [(x["type"], x["ref"], x["hyp"]) for x in r["items"]]
        check("LU-03", "漏写 to：missing=1，得分 86（6/7）",
              r["counts"]["missing"] == 1 and r["counts"]["ok"] == 6
              and r["score"] == 86 and not r["is_perfect"]
              and ("missing", "to", None) in items,
              {"counts": r["counts"], "score": r["score"], "items": items})

        r = ls.compare_text("The sheep is white.", "the ship is white")
        sub = [x for x in r["items"] if x["type"] != "ok"][0]
        check("LU-04", "sheep/ship 元音不同 → 疑似听错（启发式判断）",
              r["counts"]["wrong"] == 1 and r["counts"]["spelling"] == 0
              and sub["label"] == "疑似听错（启发式判断）"
              and "启发式" in sub["note"] and "不是语音识别" in sub["note"],
              {"counts": r["counts"], "sub": sub})

        r = ls.compare_text("I want some milk.", "i want some mikl")
        sub = [x for x in r["items"] if x["type"] != "ok"][0]
        check("LU-05", "milk/mikl 字母重排 → 拼写错误（规则判断）",
              r["counts"]["spelling"] == 1 and r["counts"]["wrong"] == 0
              and sub["label"] == "拼写错误（规则判断）" and "规则判断" in sub["note"],
              {"counts": r["counts"], "sub": sub})

        r = ls.compare_text("Please call me at eight thirty.", "please call me at eight thirty ok")
        extra = [x for x in r["items"] if x["type"] == "extra"]
        check("LU-06", "多写 ok：extra=1，得分 86（6/7，多写扣分）",
              r["counts"]["extra"] == 1 and r["score"] == 86 and not r["is_perfect"]
              and len(extra) == 1 and extra[0]["hyp"] == "ok",
              {"counts": r["counts"], "score": r["score"], "extra": extra})

        r1 = ls.compare_text("I didn't say he stole the money.", "i did not say he stole the money")
        r2 = ls.compare_text("I didn't say he stole the money.", "i didn't say he stole the money")
        r3 = ls.compare_text("I didn't say he stole the money.", "i didnt say he stole the money")
        r4 = ls.compare_text("I'll be back in an hour.", "I will be back in an hour.")
        check("LU-07", "缩写等价：didn't = did not = didnt、I'll = I will，均全对",
              r1["is_perfect"] and r2["is_perfect"] and r3["is_perfect"] and r4["is_perfect"],
              [r1["score"], r2["score"], r3["score"], r4["score"]])

        r1 = ls.compare_text("Please call me at eight thirty.", "please call me at 8:30")
        r2 = ls.compare_text("Please call me at 8:30.", "please call me at eight thirty")
        r3 = ls.compare_text("I have to get up at six.", "i have to get up at 6")
        check("LU-08", "数字等价：eight thirty = 8:30、six = 6",
              r1["is_perfect"] and r2["is_perfect"] and r3["is_perfect"],
              [r1["score"], r2["score"], r3["score"]])

        try:
            ls.compare_text("Hello world.", "   ")
            raised_empty = False
        except ValueError as e:
            raised_empty = "英文单词" in str(e) or "听写" in str(e)
        try:
            ls.compare_text("Hello world.", "你好世界")
            raised_cn = False
        except ValueError as e:
            raised_cn = "英文单词" in str(e) or "听写" in str(e)
        check("LU-09", "空答案/纯中文答案被明确拒绝（ValueError 中文提示）",
              raised_empty and raised_cn, f"empty={raised_empty} cn={raised_cn}")

        ref = "She lives in an apartment near the airport."
        hyp = "she live in an apartment near an airport extra"
        r = ls.compare_text(ref, hyp)
        c = r["counts"]
        ref_n = len(ls.normalize_text(ref))
        hyp_n = len(ls.normalize_text(hyp))
        sum_ref = c["ok"] + c["missing"] + c["wrong"] + c["spelling"]
        sum_hyp = c["ok"] + c["wrong"] + c["spelling"] + c["extra"]
        calc_score = int(round(c["ok"] / max(ref_n, hyp_n, 1) * 100))
        expect_perfect = (c["missing"] + c["wrong"] + c["spelling"] + c["extra"]) == 0
        ok_self = (sum_ref == ref_n and sum_hyp == hyp_n and r["score"] == calc_score
                   and r["is_perfect"] == expect_perfect)
        check("LU-10", "混合答案自洽：词数守恒 / 得分公式 / is_perfect",
              ok_self, {"counts": c, "ref_n": ref_n, "hyp_n": hyp_n,
                        "score": r["score"], "calc": calc_score})
        check("LU-11", "比对结果 items 每项带中文 label，类型均在五类内",
              all(x["type"] in expect_labels and x["label"] == expect_labels[x["type"]]
                  for x in r["items"]) and r["labels"] == expect_labels,
              [(x["type"], x["label"]) for x in r["items"]])

        # ---------- LU-12 题库 ----------
        items = ls.load_questions(force=True)
        focus_count = {}
        for q in items:
            focus_count[q["focus"]] = focus_count.get(q["focus"], 0) + 1
        required = all(
            isinstance(q.get("id"), str) and q["id"].startswith("L")
            and isinstance(q.get("text"), str) and q["text"].strip()
            and q.get("focus") in ("weak_form", "linking", "stress")
            and isinstance(q.get("zh"), str) and q["zh"].strip()
            and isinstance(q.get("weak_points"), list)
            and isinstance(q.get("linking_points"), list)
            and isinstance(q.get("stress_words"), list)
            and q.get("scene") and q.get("source") and q.get("difficulty") in (1, 2, 3)
            for q in items)
        ids_unique = len({q["id"] for q in items}) == len(items)
        texts_unique = len({" ".join(q["text"].lower().split()) for q in items}) == len(items)
        check("LU-12", "题库首期 30 句：弱读/连读/重音各 10 句，字段完整且不重复",
              len(items) == 30 and focus_count == {"weak_form": 10, "linking": 10, "stress": 10}
              and required and ids_unique and texts_unique
              and all(any(q.get(k) for k in ("weak_points", "linking_points", "stress_words"))
                      for q in items),
              {"count": len(items), "by_focus": focus_count, "required": required,
               "ids_unique": ids_unique, "texts_unique": texts_unique})

        quiz = ls.build_quiz("all", 5)
        pub_keys = {"id", "focus", "focus_zh", "difficulty", "has_slow", "has_normal"}
        no_text_leak = all(set(x.keys()) == pub_keys for x in quiz["items"])
        check("LU-13", "组卷：默认 5 句且不返回原文/翻译/训练点",
              quiz["count"] == 5 and len(quiz["items"]) == 5 and no_text_leak
              and all("text" not in json.dumps(x) for x in quiz["items"]),
              quiz)

        quiz_w = ls.build_quiz("weak_form", 5)
        quiz_l = ls.build_quiz("linking", 5)
        quiz_s = ls.build_quiz("stress", 5)
        check("LU-14", "分方向组卷：weak_form / linking / stress 各 5 句且方向正确",
              all(q["focus"] == "weak_form" for q in quiz_w["items"])
              and all(q["focus"] == "linking" for q in quiz_l["items"])
              and all(q["focus"] == "stress" for q in quiz_s["items"])
              and all(q["count"] == 5 for q in (quiz_w, quiz_l, quiz_s)),
              [quiz_w["count"], quiz_l["count"], quiz_s["count"]])

        bad_errors = []
        for f, c in [("bogus", 5), ("all", 0), ("all", 11), ("all", -1)]:
            try:
                ls.build_quiz(f, c)
                bad_errors.append(False)
            except ValueError as e:
                bad_errors.append(bool(str(e)) and any("\u4e00" <= ch <= "\u9fff" for ch in str(e)))
        check("LU-15", "非法 focus / count 被拒绝且为中文错误提示",
              all(bad_errors), bad_errors)

        quiz_r = ls.build_quiz("review", 5)
        check("LU-16", "错题复习无错题时：回退新题 5 句并明确提示",
              quiz_r["count"] == 5 and quiz_r["fallback"] is True
              and "暂无" in quiz_r["message"], quiz_r.get("message"))

        original_get_mistakes = db.get_listening_mistakes
        try:
            db.get_listening_mistakes = lambda limit=50, only_pending=True: [{"question_id": "L001"}]
            partial_review = ls.build_quiz("review", count=4)
        finally:
            db.get_listening_mistakes = original_get_mistakes
        check("LU-16b", "错题复习补齐提示使用实际请求题量",
              partial_review["count"] == 4
              and partial_review["message"] == "待复习错题不足 4 句，已用新题补齐。",
              {"count": partial_review["count"], "message": partial_review["message"]})

        # ---------- 音频缓存（真实 say/afconvert，临时 audio 目录） ----------
        q = ls.get_question("L001")
        path_n, err_n = vs.ensure_listening_audio(q["text"], 170)
        path_s, err_s = vs.ensure_listening_audio(q["text"], 120)
        ok_n = bool(path_n and os.path.isfile(path_n) and open(path_n, "rb").read(4) == b"RIFF")
        ok_s = bool(path_s and os.path.isfile(path_s) and open(path_s, "rb").read(4) == b"RIFF")
        same_name_l = os.path.basename(path_n) == vs.listening_audio_filename(q["text"], 170)
        in_listen_dir = os.path.dirname(os.path.realpath(path_n)) == os.path.realpath(
            os.path.join(audio_dir, "listening"))
        size_n = os.path.getsize(path_n) if ok_n else 0
        size_s = os.path.getsize(path_s) if ok_s else 0
        check("LU-17", "听力音频生成 wav：常速 170 与慢速 120，存放在 audio/listening/ 内容寻址命名",
              ok_n and ok_s and same_name_l and in_listen_dir and size_s > size_n > 1000,
              {"normal": (path_n, size_n, err_n), "slow": (path_s, size_s, err_s)})

        mtime_before = os.path.getmtime(path_n)
        hash_before = hashlib.sha256(open(path_n, "rb").read()).hexdigest()
        time.sleep(0.05)
        path_n2, _ = vs.ensure_listening_audio(q["text"], 170)
        hash_after = hashlib.sha256(open(path_n2, "rb").read()).hexdigest()
        check("LU-18", "音频缓存命中：同文本同语速复用同一文件与内容（不重复生成）",
              path_n2 == path_n and hash_after == hash_before
              and os.path.getmtime(path_n) >= mtime_before,
              (path_n, path_n2))

        # K-14 cleanup_audio 只扫 audio/ 顶层，不会删 listening/ 子目录
        vs._last_cleanup = 0.0
        vs.cleanup_audio(max_age_hours=0, audio_dir=audio_dir)
        still = os.path.isfile(path_n) and os.path.isfile(path_s)
        check("LU-19", "K-14 cleanup_audio 不误删 audio/listening/ 下的听力缓存",
              still, still)

        # 活动保护：正在生成的文件即使 TTL=0 也不删
        lpdir = vs.listening_audio_dir()
        active_file = os.path.join(lpdir, "listen_active_test_170.wav")
        with open(active_file, "wb") as f:
            f.write(b"RIFF" + b"0" * 100)
        vs._mark_active(os.path.realpath(active_file))
        try:
            st1 = vs.cleanup_listening_cache(max_age_hours=0, audio_dir=audio_dir)
            kept_active = os.path.isfile(active_file)
        finally:
            vs._unmark_active(os.path.realpath(active_file))
        old_removed = not os.path.isfile(path_n) and not os.path.isfile(path_s)
        check("LU-20", "cleanup_listening_cache 跳过活动文件，同时正常清理过期缓存",
              kept_active and old_removed and st1["skipped"] >= 1 and st1["deleted"] >= 2,
              {"stats": st1, "kept": kept_active, "old_removed": old_removed})

        # TTL 清理：解除活动后 TTL=0 应删除上面 active_file
        st2 = vs.cleanup_listening_cache(max_age_hours=0, audio_dir=audio_dir)
        removed = not os.path.isfile(active_file)
        leftovers = [n for n in os.listdir(lpdir) if n.startswith("tmp_listen_")]
        check("LU-21", "cleanup_listening_cache 解除活动后 TTL=0 正常清理，且无 tmp 残留",
              removed and st2["deleted"] >= 1 and not leftovers,
              {"stats": st2, "leftovers": leftovers})

        # 容量上限：3 个 1MB 文件，上限 1.5MB → 至少删掉最旧的
        now = time.time()
        for idx in range(3):
            p = os.path.join(lpdir, f"listen_cap_{idx}_170.wav")
            with open(p, "wb") as f:
                f.write(b"0" * (1024 * 1024))
            os.utime(p, (now - 100 + idx, now - 100 + idx))
        st3 = vs.cleanup_listening_cache(max_age_hours=999, max_total_mb=1.5,
                                         audio_dir=audio_dir, now=now)
        remain = sorted(n for n in os.listdir(lpdir) if n.startswith("listen_cap_"))
        remain_bytes = sum(os.path.getsize(os.path.join(lpdir, n)) for n in remain)
        check("LU-22", "cleanup_listening_cache 总量上限：超限时按最旧优先删除",
              st3["deleted"] == 2 and len(remain) == 1 and remain_bytes <= int(1.5 * 1024 * 1024),
              {"stats": st3, "remain": remain, "bytes": remain_bytes})

        # 非听力文件/子目录/符号链接不误删
        keep_txt = os.path.join(lpdir, "keep.txt")
        with open(keep_txt, "w") as f:
            f.write("keep")
        sub = os.path.join(lpdir, "sub")
        os.makedirs(sub, exist_ok=True)
        sub_wav = os.path.join(sub, "listen_sub_170.wav")
        with open(sub_wav, "wb") as f:
            f.write(b"RIFF" + b"0" * 50)
        st4 = vs.cleanup_listening_cache(max_age_hours=0, max_total_mb=999,
                                         audio_dir=audio_dir)
        check("LU-23", "cleanup_listening_cache 不递归子目录、不删非 listen_ 文件",
              os.path.isfile(keep_txt) and os.path.isfile(sub_wav),
              {"stats": st4})

        # ---------- 数据库：听力表与事务 ----------
        with db.connection() as conn:
            tables = {r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        check("LU-24", "新增两张听力表 listening_records / listening_mistakes 已创建（旧表保留）",
              {"listening_records", "listening_mistakes"} <= tables
              and {"practice_records", "error_bank", "dialogue_sessions",
                   "dialogue_turns", "weak_points"} <= tables,
              sorted(tables))

        rid, mid = db.add_listening_record(
            "L001", "weak_form", "I want to go to the store.", "i want to go store", 71, False,
            2, 0, 0, 0, "normal", 1, {"items": [], "counts": {}},
            mistake_types=["missing"], wrong_words=[{"ref": "to", "type": "missing"}], tips=["t"])
        rid2, mid2 = db.add_listening_record(
            "L001", "weak_form", "I want to go to the store.", "", 0, False,
            1, 0, 0, 0, "slow", 2, {"items": [], "counts": {}},
            mistake_types=["missing"], wrong_words=[], tips=["t"])
        m = db.get_listening_mistakes(50)
        same_mistake = len([x for x in m if x["question_id"] == "L001"])
        check("LU-25", "同题重复答错：成绩新增 2 条，错题表仅 1 行且 review_count 递增",
              rid > 0 and rid2 > rid and mid == mid2 and same_mistake == 1
              and next(x for x in m if x["id"] == mid)["review_count"] == 2,
              {"rid": rid, "rid2": rid2, "mid": mid, "mid2": mid2, "same": same_mistake})

        db.add_listening_record(
            "L001", "weak_form", "I want to go to the store.", "I want to go to the store",
            100, True, 0, 0, 0, 0, "normal", 1, {"items": [], "counts": {}})
        pending_ids = [x["question_id"] for x in db.get_listening_mistakes(50)]
        check("LU-26", "同题答对后：错题自动移出待复习（mastered=1）",
              "L001" not in pending_ids, pending_ids)

        # 错题原子回滚：记录 INSERT 成功后错题序列化抛异常 → 整笔事务回滚，连接关闭
        before_stats = db.get_listening_stats()
        failed = None
        try:
            db.add_listening_record(
                "L002", "weak_form", "What can I do for you?", "bad", 20, False,
                1, 1, 0, 0, "normal", 1, {"items": [], "counts": {}},
                mistake_types=["wrong"], wrong_words=[object()], tips=[])
        except Exception as e:
            failed = type(e).__name__
        after_stats = db.get_listening_stats()
        # 失败后立刻继续写入（若连接泄漏/锁死，这里会失败）
        rid_ok, _ = db.add_listening_record(
            "L003", "weak_form", "I have to get up at six.", "I have to get up at six.",
            100, True, 0, 0, 0, 0, "normal", 1, {"items": [], "counts": {}})
        after_ok = db.get_listening_stats()
        with db.connection() as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            orphan = conn.execute(
                "SELECT COUNT(*) c FROM listening_records WHERE question_id='L002'"
            ).fetchone()["c"]
        check("LU-27", "错题写入异常：整笔事务回滚（无 L002 残留），异常后仍可继续正常写入",
              failed == "TypeError" and before_stats["total"] == after_stats["total"]
              and orphan == 0 and after_ok["total"] == before_stats["total"] + 1
              and rid_ok > 0 and integrity == "ok",
              {"failed": failed, "before": before_stats["total"],
               "after_fail": after_stats["total"], "after_ok": after_ok["total"],
               "orphan": orphan, "integrity": integrity})

        # ---------- 教练能力口径（真实读 listening_records） ----------
        a0 = cd._assess_listening()
        ab = cd.assess_abilities()["listening"]
        check("LU-28", "Coach 听力评估读取真实 listening_records：样本数/平均分与库一致",
              ab["sample_count"] == after_ok["total"] and ab["accuracy"] == after_ok["avg_score"]
              and ab["sample_insufficient"] == (after_ok["total"] < cd.MIN_SAMPLE),
              {"assess": ab, "stats": after_ok})

        # 空库口径：新库无记录时保持原返回（样本不足 + 固定文案）
        tmp_empty = tempfile.mkdtemp(prefix="ea_unit_listen_empty_")
        try:
            code = (
                "import os,sys,json; os.chdir(%r); sys.path.insert(0,%r);"
                "import coach_data as cd; print(json.dumps(cd._assess_listening(), ensure_ascii=False))"
                % (sa, sa)
            )
            # 直接调用 _assess_listening 会使用当前 study.db（已有记录），故改为临时 DB 路径验证
            # 使用独立临时 DB 文件：改 db._DB_PATH 后重置 schema 标志
            import coach_data  # noqa: F811
            old_path = db._DB_PATH
            empty_db = os.path.join(tmp_empty, "study.db")
            db._DB_PATH = empty_db
            db._schema_ready = False
            try:
                empty_a = cd._assess_listening()
            finally:
                db._DB_PATH = old_path
                db._schema_ready = False
        finally:
            shutil.rmtree(tmp_empty, ignore_errors=True)
        check("LU-29", "Coach 听力评估空库：如实返回样本不足 + 原文案（不虚构数据）",
              empty_a == {"sample_insufficient": True,
                          "note": "尚未开展听力训练，暂无听写数据。", "sample_count": 0},
              empty_a)

        rv = cs.build_review_queue()
        listen_items = [x for x in rv["items"] if x["type"] == "听力"]
        # 此时 L001 已答对移出，L002 回滚未写入；应无待复习听力错题
        check("LU-30", "Coach 复习队列：无待复习听力错题时不出现听力条目",
              listen_items == [], listen_items)

        plan = cs.build_daily_plan()
        listening_task = next(t for t in plan["tasks"] if t["key"] == "listening")
        check("LU-31", "Coach 每日计划使用现行听力训练文案",
              "待开发" not in listening_task["action"]
              and "听音频" in listening_task["action"]
              and "弱读、连读和重音" in listening_task["focus"],
              {"action": listening_task["action"], "focus": listening_task["focus"]})

    except Exception as e:
        import traceback
        traceback.print_exc()
        check("UNIT-EXC", "单元测试执行异常", False, repr(e))
    finally:
        try:
            os.chdir(ROOT)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for c in CASES if c["ok"])
    total = len(CASES)
    out = {
        "suite": "unit_listening_v11",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed, "total": total, "cases": CASES,
    }
    with open(os.path.join(RESULTS_DIR, "unit_listening_v11.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n单元测试结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
