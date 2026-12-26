# -*- coding: utf-8 -*-
"""
Listening Agent V1.0 端到端测试（独立临时副本 + 随机端口，绝不触碰真实 study.db/知识库）。

覆盖：
  - 未登录访问 /listening 与听力 API（302/401）
  - 登录后页面/静态资源/导航入口
  - 组卷（综合/弱读/连读/重音/错题复习、数量与参数校验、不泄露原文）
  - 音频（常速 170 / 慢速 120、缓存命中、非法参数、安全响应头）
  - 提交对照（五类标签、全对/漏写/疑似听错/拼写错误/多写、错误校验、CSRF 拦截）
  - 错题复习队列与 Coach 能力/复习队列/报告接入
  - 历史记录与统计一致性
  - 并发提交 / 并发合成同一音频
  - 数据库故障注入（约束错误、事务中途异常回滚、之后继续写入）
  - 服务重启后听力数据持久化、退出/重新登录
  - 真实数据隔离核对（真实 study.db 与 6 个知识库 JSON 哈希在测试前后不变）

用法：python3 tests/listening_v11_e2e.py
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import regression_v101 as R  # noqa: E402

RESULTS_DIR = os.path.join(ROOT, "tests", "results")
REAL_DB = os.path.join(ROOT, "Sentence_Agent", "study.db")
REAL_DATA = os.path.join(ROOT, "English_Agent", "data")
REAL_AUDIO = os.path.join(ROOT, "Sentence_Agent", "audio")
CASES = []

EXPECT_LABELS = {
    "ok": "正确",
    "spelling": "拼写错误（规则判断）",
    "wrong": "疑似听错（启发式判断）",
    "missing": "漏写",
    "extra": "多写",
}


def check(cid, name, ok, detail=""):
    CASES.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:900]})
    print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f"  -> {detail}"))
    return bool(ok)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_real():
    db_sha = sha256_file(REAL_DB) if os.path.isfile(REAL_DB) else None
    kb = {}
    for name in sorted(os.listdir(REAL_DATA)):
        if name.endswith(".json"):
            kb[name] = sha256_file(os.path.join(REAL_DATA, name))
    audio = []
    if os.path.isdir(REAL_AUDIO):
        for root_dir, _, files in os.walk(REAL_AUDIO):
            for fn in files:
                p = os.path.join(root_dir, fn)
                audio.append(os.path.relpath(p, REAL_AUDIO))
    return {"db_sha": db_sha, "kb": kb, "audio": sorted(audio)}


def has_cn(s):
    return isinstance(s, str) and any("\u4e00" <= ch <= "\u9fff" for ch in s)


def db_counts(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        out = {}
        for t in ("practice_records", "error_bank", "dialogue_sessions",
                  "dialogue_turns", "weak_points", "listening_records",
                  "listening_mistakes"):
            try:
                out[t] = con.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
            except sqlite3.Error:
                out[t] = None
        return out
    finally:
        con.close()


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    real_before = snapshot_real()
    tmp = tempfile.mkdtemp(prefix="ea_listening_e2e_")
    proc = None
    pw_hash = None
    env = None
    port = None
    sa = None
    try:
        R.copy_tree(tmp)
        sa = os.path.join(tmp, "Sentence_Agent")
        db_path = os.path.join(sa, "study.db")
        audio_root = os.path.join(sa, "audio")
        pw_hash = R.make_password_hash(sa)
        env = R.server_env(pw_hash)
        port = R.free_port()
        proc = R.start_server(sa, port, env, os.path.join(tmp, "server.log"))
        c = R.Client(port)

        # ---------- 未登录访问 ----------
        r = c.req("GET", "/listening")
        r2 = c.req("GET", "/api/listening/quiz")
        check("E2E-01", "未登录访问 /listening → 302 登录页（带 next），听力 API → 401",
              r.status == 302 and "/login?" in r.header("location")
              and "next=%2Flistening" in r.header("location")
              and r2.status == 401 and "未登录" in (r2.json() or {}).get("message", ""),
              {"page": r.status, "loc": r.header("location"), "api": r2.status})

        unauth = []
        for m, p, body in [
            ("GET", "/api/listening/audio?qid=L001&rate=normal", None),
            ("GET", "/api/listening/history", None),
            ("GET", "/api/listening/mistakes", None),
            ("POST", "/api/listening/submit", {"question_id": "L001", "answer": "x"}),
            ("POST", "/api/listening/review", {"mistake_id": 1}),
        ]:
            rr = c.req(m, p, body)
            unauth.append((p, rr.status, (rr.json() or {}).get("message", "")))
        check("E2E-02", "全部听力私人 API 未登录均 401（含音频/历史/错题/提交/复习）",
              all(s == 401 and "未登录" in msg for _, s, msg in unauth), unauth)

        # ---------- 登录 + 页面 ----------
        lr = c.login()
        check("E2E-03", "登录成功并拿到 session + csrf",
              lr.status == 200 and c.cookie and c.csrf, (lr.status, bool(c.cookie), bool(c.csrf)))

        r = c.req("GET", "/listening")
        html = r.text
        no_inline_script = all(
            re.search(r'<script[^>]*\bsrc=', m.group(0)) is not None
            for m in re.finditer(r"<script\b[^>]*>", html))
        no_inline_handler = re.search(r'\son[a-z]+\s*=\s*"', html) is None
        check("E2E-04", "登录后 /listening 返回 200 HTML，无内联脚本/内联事件（CSP 合规）",
              r.status == 200 and "text/html" in r.header("content-type")
              and "英语听力听写 Agent" in html and "/static/listening.js" in html
              and "/static/auth_helper.js" in html and 'id="answer"' in html
              and "只支持打字听写" in html and no_inline_script and no_inline_handler,
              {"status": r.status, "no_inline_script": no_inline_script,
               "no_inline_handler": no_inline_handler})

        sr = c.req("GET", "/api/auth/status")
        check("E2E-05", "登录后 /api/auth/status authenticated=true",
              sr.status == 200 and (sr.json() or {}).get("authenticated") is True, sr.json())

        js = c.req("GET", "/static/listening.js")
        css = c.req("GET", "/static/listening.css")
        check("E2E-06", "静态资源 listening.js / listening.css 200 且类型正确",
              js.status == 200 and "javascript" in js.header("content-type")
              and css.status == 200 and "text/css" in css.header("content-type")
              and "拼写错误（规则）" in js.text and "疑似听错（启发式）" in js.text
              and ".diff-word" in css.text,
              {"js": js.status, "css": css.status})

        nav_ok = []
        for p in ("/app", "/dialogue", "/coach"):
            pr = c.req("GET", p)
            nav_ok.append(pr.status == 200 and 'href="/listening"' in pr.text
                          and 'id="logout-link"' in pr.text)
        check("E2E-07", "造句/口语/教练三个页面导航均新增「听力训练」入口且保留退出登录",
              all(nav_ok), nav_ok)

        # ---------- 组卷 ----------
        r = c.req("GET", "/api/listening/quiz")
        quiz = r.json() or {}
        items = quiz.get("items") or []
        pub_keys = {"id", "focus", "focus_zh", "difficulty", "has_slow", "has_normal"}
        no_leak = all(set(x.keys()) == pub_keys for x in items)
        check("E2E-08", "默认组卷：5 句综合题，不返回原文/翻译/训练点",
              r.status == 200 and quiz.get("focus") == "all" and quiz.get("count") == 5
              and len(items) == 5 and len({x["id"] for x in items}) == 5 and no_leak
              and "text" not in json.dumps(items, ensure_ascii=False),
              {"status": r.status, "count": quiz.get("count"), "keys": [sorted(x.keys()) for x in items[:1]]})

        focus_ok = True
        focus_detail = {}
        for f, zh in (("weak_form", "弱读"), ("linking", "连读"), ("stress", "重音")):
            rr = c.req("GET", f"/api/listening/quiz?focus={f}&count=5")
            jj = rr.json() or {}
            its = jj.get("items") or []
            ok = (rr.status == 200 and jj.get("focus") == f and jj.get("count") == 5
                  and len(its) == 5 and all(x["focus"] == f and x["focus_zh"] == zh for x in its)
                  and "text" not in json.dumps(its, ensure_ascii=False))
            focus_ok = focus_ok and ok
            focus_detail[f] = {"status": rr.status, "count": jj.get("count"),
                               "focuses": sorted({x["focus"] for x in its})}
        rr = c.req("GET", "/api/listening/quiz?focus=all&count=3")
        check("E2E-09", "分方向组卷：弱读/连读/重音各 5 句且方向正确；count=3 生效",
              focus_ok and rr.status == 200 and len((rr.json() or {}).get("items") or []) == 3,
              focus_detail)

        bad = []
        for qs in ("focus=bogus", "focus=all&count=0", "focus=all&count=11",
                   "focus=all&count=-1", "focus=all&count=abc", "focus=all&count=1.5"):
            rr = c.req("GET", "/api/listening/quiz?" + qs)
            jj = rr.json() or {}
            bad.append((qs, rr.status, jj.get("error", ""), has_cn(jj.get("error", ""))))
        check("E2E-10", "组卷非法参数：全部 400 且中文错误提示",
              all(s == 400 and cn for _, s, _, cn in bad), bad)

        r = c.req("GET", "/api/listening/quiz?focus=review")
        rev = r.json() or {}
        check("E2E-11", "错题复习（暂无错题）：回退 5 句新题并明确提示",
              r.status == 200 and rev.get("count") == 5 and rev.get("fallback") is True
              and "暂无" in rev.get("message", ""), {"message": rev.get("message")})

        # ---------- 音频 ----------
        a_n = c.req("GET", "/api/listening/audio?qid=L001&rate=normal")
        h_n = sha256_bytes(a_n.body)
        check("E2E-12", "常速音频 L001：200 audio/wav，RIFF 头，安全响应头齐全",
              a_n.status == 200 and a_n.header("content-type").startswith("audio/wav")
              and a_n.body[:4] == b"RIFF" and len(a_n.body) > 1000
              and "script-src 'self'" in a_n.header("content-security-policy")
              and a_n.header("x-content-type-options") == "nosniff"
              and a_n.header("x-frame-options") == "DENY",
              {"status": a_n.status, "size": len(a_n.body), "ctype": a_n.header("content-type")})

        a_s = c.req("GET", "/api/listening/audio?qid=L001&rate=slow")
        ldir = os.path.join(audio_root, "listening")
        cache_files = sorted(f for f in os.listdir(ldir) if f.startswith("listen_")) \
            if os.path.isdir(ldir) else []
        a_n2 = c.req("GET", "/api/listening/audio?qid=L001&rate=normal")
        cache_files2 = sorted(f for f in os.listdir(ldir) if f.startswith("listen_")) \
            if os.path.isdir(ldir) else []
        check("E2E-13", "慢速音频 120 可播放且比常速长；缓存 2 个文件，重复请求命中缓存",
              a_s.status == 200 and a_s.body[:4] == b"RIFF"
              and len(a_s.body) > len(a_n.body)
              and len(cache_files) == 2
              and any(f.endswith("_170.wav") for f in cache_files)
              and any(f.endswith("_120.wav") for f in cache_files)
              and a_n2.status == 200 and sha256_bytes(a_n2.body) == h_n
              and cache_files2 == cache_files,
              {"sizes": [len(a_n.body), len(a_s.body)], "cache": cache_files})

        err_audio = []
        for qs, expect in (("qid=ZZZ&rate=normal", 404), ("qid=L001&rate=fast", 400),
                           ("qid=L001", 200), ("rate=normal", 400),
                           ("qid=..%2F..%2Fetc%2Fpasswd&rate=normal", 404)):
            rr = c.req("GET", "/api/listening/audio?" + qs)
            jj = rr.json() if rr.status != 200 else None
            msg = (jj or {}).get("error", "")
            err_audio.append((qs, rr.status, expect, msg, expect == 200 or has_cn(msg)))
        after_err_files = sorted(f for f in os.listdir(ldir) if f.startswith("listen_"))
        tmp_left = [f for f in os.listdir(ldir) if f.startswith("tmp_listen_")]
        # qid=L001 无 rate 默认 normal → 200 合法；只检查错误类
        check("E2E-14", "音频参数校验：未知题 404 / 非法 rate 400 / 缺 qid 400 / 路径穿越 404，均中文提示且无垃圾文件",
              all(ok for _, _, _, _, ok in err_audio)
              and all(s == e for _, s, e, _, _ in err_audio)
              and after_err_files == cache_files and not tmp_left,
              {"results": err_audio, "files": after_err_files, "tmp": tmp_left})

        # ---------- 提交对照 ----------
        r = c.post("/api/listening/submit", {
            "question_id": "L001", "answer": "I want to go to the store.",
            "rate": "normal", "plays": 2})
        j = r.json() or {}
        check("E2E-15", "全对提交 L001：100 分、is_perfect、五类标签文案精确、不加入错题",
              r.status == 200 and j.get("score") == 100 and j.get("is_perfect") is True
              and j.get("counts") == {"ok": 7, "missing": 0, "wrong": 0, "spelling": 0, "extra": 0}
              and j.get("labels") == EXPECT_LABELS and j.get("added_to_review") is False
              and j.get("ref_text") == "I want to go to the store."
              and j.get("zh") == "我想去商店。" and isinstance(j.get("tips"), list)
              and len(j["tips"]) >= 1 and j.get("focus") == "weak_form",
              {"status": r.status, "score": j.get("score"), "counts": j.get("counts"),
               "labels": j.get("labels"), "review": j.get("added_to_review")})

        r = c.post("/api/listening/submit", {
            "question_id": "L001", "answer": "i want to go the store.",
            "rate": "normal", "plays": 1})
        j14 = r.json() or {}
        items14 = [(x["type"], x["ref"], x["hyp"], x["label"]) for x in j14.get("items", [])]
        check("E2E-16", "漏写 to 提交：86 分、missing=1、标签「漏写」、自动加入复习队列",
              r.status == 200 and j14.get("score") == 86 and j14.get("is_perfect") is False
              and j14.get("counts", {}).get("missing") == 1
              and ("missing", "to", None, "漏写") in items14
              and j14.get("added_to_review") is True
              and isinstance(j14.get("mistake_id"), int) and j14.get("rate") == "normal"
              and j14.get("plays") == 1,
              {"score": j14.get("score"), "counts": j14.get("counts"),
               "missing_item": [x for x in items14 if x[0] == "missing"]})

        r = c.post("/api/listening/submit", {
            "question_id": "L002", "answer": "what ken i do for you",
            "rate": "slow", "plays": 3})
        j17 = r.json() or {}
        wrong_items = [x for x in j17.get("items", []) if x["type"] == "wrong"]
        check("E2E-17", "疑似听错（启发式判断）：can→ken 归入 wrong，83 分，不冒充分数识别",
              r.status == 200 and j17.get("counts", {}).get("wrong") == 1
              and j17.get("score") == 83 and len(wrong_items) == 1
              and wrong_items[0]["label"] == "疑似听错（启发式判断）"
              and "启发式" in wrong_items[0]["note"] and "不是语音识别" in wrong_items[0]["note"],
              {"counts": j17.get("counts"), "score": j17.get("score"), "wrong": wrong_items})

        r = c.post("/api/listening/submit", {
            "question_id": "L003", "answer": "i have to get up at sixx",
            "rate": "normal", "plays": 1})
        j18 = r.json() or {}
        sp_items = [x for x in j18.get("items", []) if x["type"] == "spelling"]
        check("E2E-18", "拼写错误（规则判断）：six→sixx 归入 spelling，86 分",
              r.status == 200 and j18.get("counts", {}).get("spelling") == 1
              and j18.get("score") == 86 and len(sp_items) == 1
              and sp_items[0]["label"] == "拼写错误（规则判断）"
              and "规则判断" in sp_items[0]["note"],
              {"counts": j18.get("counts"), "spelling": sp_items})

        r = c.post("/api/listening/submit", {
            "question_id": "L005", "answer": "do you want a cup of tea now",
            "rate": "mixed", "plays": 4})
        j19 = r.json() or {}
        ex_items = [x for x in j19.get("items", []) if x["type"] == "extra"]
        check("E2E-19", "多写 now：extra=1、88 分（7/8，多写扣分）、标签「多写」",
              r.status == 200 and j19.get("counts", {}).get("extra") == 1
              and j19.get("score") == 88 and len(ex_items) == 1
              and ex_items[0]["hyp"] == "now" and ex_items[0]["label"] == "多写"
              and j19.get("added_to_review") is True and j19.get("rate") == "mixed",
              {"counts": j19.get("counts"), "score": j19.get("score"), "extra": ex_items})

        before_invalid = db_counts(db_path)["listening_records"]
        invalid_cases = [
            ("empty", {"question_id": "L001", "answer": ""}, 400),
            ("spaces", {"question_id": "L001", "answer": "   "}, 400),
            ("chinese", {"question_id": "L001", "answer": "我不知道"}, 400),
            ("too_long", {"question_id": "L001", "answer": "a " * 600}, 400),
            ("missing_qid", {"answer": "hello"}, 400),
            ("unknown_qid", {"question_id": "L999", "answer": "hello"}, 404),
            ("bad_rate", {"question_id": "L001", "answer": "hello", "rate": "fast"}, 400),
            ("plays_neg", {"question_id": "L001", "answer": "hello", "plays": -1}, 400),
            ("plays_high", {"question_id": "L001", "answer": "hello", "plays": 1000}, 400),
            ("plays_str", {"question_id": "L001", "answer": "hello", "plays": "abc"}, 400),
            ("plays_bool", {"question_id": "L001", "answer": "hello", "plays": True}, 400),
        ]
        inv_results = []
        for name, body, expect in invalid_cases:
            rr = c.post("/api/listening/submit", body)
            msg = (rr.json() or {}).get("error", "")
            inv_results.append((name, rr.status, expect, msg, has_cn(msg)))
        rr = c.post("/api/listening/submit", ["not", "a", "dict"])
        inv_results.append(("non_dict", rr.status, 400, (rr.json() or {}).get("error", ""),
                            has_cn((rr.json() or {}).get("error", ""))))
        after_invalid = db_counts(db_path)["listening_records"]
        check("E2E-20", "提交非法字段/非法输入全部明确中文错误（400/404），数据库无新增记录",
              all(s == e and cn for _, s, e, _, cn in inv_results)
              and before_invalid == after_invalid == 5,
              {"results": inv_results, "before": before_invalid, "after": after_invalid})

        r = c.req("POST", "/api/listening/submit", {"question_id": "L001", "answer": "i want to go to the store"})
        r2 = c.post("/api/listening/submit", {"question_id": "L001", "answer": "i want to go to the store"},
                    csrf=False, headers={"X-CSRF-Token": "forged-token"})
        after_csrf = db_counts(db_path)["listening_records"]
        check("E2E-21", "CSRF 拦截：无令牌 / 伪造令牌提交听力答案均 403，不写库",
              r.status == 403 and r2.status == 403 and after_csrf == before_invalid
              and "CSRF" in (r.json() or {}).get("error", "")
              and "CSRF" in (r2.json() or {}).get("error", ""),
              {"no_token": r.status, "forged": r2.status, "records": after_csrf})

        # ---------- 重复答错 → 答对移出 ----------
        r = c.post("/api/listening/submit", {
            "question_id": "L001", "answer": "i want to go the store", "rate": "normal", "plays": 1})
        jj = r.json() or {}
        mid_l001 = jj.get("mistake_id")
        r2 = c.post("/api/listening/submit", {
            "question_id": "L001", "answer": "I want to go to the store.", "rate": "normal", "plays": 1})
        jj2 = r2.json() or {}
        rm = c.req("GET", "/api/listening/mistakes?limit=50")
        mis_items = (rm.json() or {}).get("items") or []
        check("E2E-22", "同题再答错累加复习次数；答对后自动移出待复习；错题表仍只 1 行",
              r.status == 200 and jj.get("added_to_review") is True and mid_l001
              and r2.status == 200 and jj2.get("is_perfect") is True and jj2.get("added_to_review") is False
              and all(m["question_id"] != "L001" for m in mis_items)
              and db_counts(db_path)["listening_mistakes"] == 4  # L001,L002,L003,L005 各一行
              and db_counts(db_path)["listening_records"] == 7,
              {"mid": mid_l001, "pending": [m["question_id"] for m in mis_items],
               "counts": db_counts(db_path)})

        # ---------- 标记复习 / 错题本 ----------
        l002 = next((m for m in mis_items if m["question_id"] == "L002"), None)
        r = c.post("/api/listening/review", {"mistake_id": l002["id"] if l002 else 999})
        rm2 = c.req("GET", "/api/listening/mistakes?limit=50")
        mis2 = (rm2.json() or {}).get("items") or []
        bad_rev = []
        for body, expect in (({"mistake_id": 0}, 400), ({"mistake_id": "abc"}, 400),
                             ({"mistake_id": 999999}, 404), ({}, 400)):
            rr = c.post("/api/listening/review", body)
            bad_rev.append((body, rr.status, expect, (rr.json() or {}).get("error", "")))
        rr_nocsrf = c.req("POST", "/api/listening/review", {"mistake_id": l002["id"] if l002 else 1})
        check("E2E-23", "标记已掌握：L002 移出待复习；非法 mistake_id 400/404；无 CSRF 403",
              r.status == 200 and (r.json() or {}).get("ok") is True
              and all(m["question_id"] != "L002" for m in mis2)
              and sorted(m["question_id"] for m in mis2) == ["L003", "L005"],
              {"mark": r.status, "pending": [m["question_id"] for m in mis2],
               "bad": bad_rev, "nocsrf": rr_nocsrf.status})
        check("E2E-24", "错题复习接口校验：非法 body 400/404 中文提示，无 CSRF 403",
              all(s == e and has_cn(msg) for _, s, e, msg in bad_rev)
              and rr_nocsrf.status == 403,
              {"bad": bad_rev, "nocsrf": rr_nocsrf.status})

        # ---------- 历史 / 错题结构 ----------
        r = c.req("GET", "/api/listening/history?limit=20")
        hist = r.json() or {}
        hist_items = hist.get("items") or []
        stats = hist.get("stats") or {}
        con = sqlite3.connect(db_path)
        con.row_factory = sqlite3.Row
        row = con.execute("SELECT COUNT(*) c, AVG(score) a, COALESCE(SUM(is_perfect=1),0) p FROM listening_records").fetchone()
        con.close()
        check("E2E-25", "历史记录：倒序、条数与统计（total/avg_score/perfect_count）与数据库一致",
              r.status == 200 and len(hist_items) == min(20, row["c"]) and row["c"] == 7
              and stats.get("total") == row["c"]
              and stats.get("avg_score") == round(row["a"], 1)
              and stats.get("perfect_count") == row["p"]
              and all(hist_items[i]["id"] > hist_items[i + 1]["id"] for i in range(len(hist_items) - 1))
              and hist_items[0]["question_id"] == "L001" and hist_items[0]["is_perfect"] == 1,
              {"stats": stats, "db": {"c": row["c"], "avg": round(row["a"], 1), "p": row["p"]},
               "first": hist_items[0] if hist_items else None})

        r = c.req("GET", "/api/listening/mistakes?limit=50")
        mitems = (r.json() or {}).get("items") or []
        ok_struct = all(isinstance(m.get("mistake_types"), list) and isinstance(m.get("wrong_words"), list)
                        and isinstance(m.get("tips"), list) and m.get("mastered") == 0
                        and m.get("review_count", 0) >= 1 for m in mitems)
        l003m = next((m for m in mitems if m["question_id"] == "L003"), {})
        l005m = next((m for m in mitems if m["question_id"] == "L005"), {})
        check("E2E-26", "错题本：只列待复习、JSON 字段已解析，错因含五类精确标签",
              r.status == 200 and ok_struct and len(mitems) == 2
              and l003m.get("mistake_types") == ["spelling"]
              and l005m.get("mistake_types") == ["extra"]
              and l003m.get("focus") == "weak_form" and l005m.get("focus") == "weak_form",
              {"items": [(m["question_id"], m["mistake_types"], m["review_count"]) for m in mitems]})

        # 历史/错题非法 limit
        bad_lim = []
        for p in ("/api/listening/history?limit=0", "/api/listening/history?limit=101",
                  "/api/listening/history?limit=abc", "/api/listening/mistakes?limit=0",
                  "/api/listening/mistakes?limit=201", "/api/listening/mistakes?limit=x"):
            rr = c.req("GET", p)
            bad_lim.append((p, rr.status, (rr.json() or {}).get("error", ""), has_cn((rr.json() or {}).get("error", ""))))
        check("E2E-27", "历史/错题 limit 非法 → 400 中文提示",
              all(s == 400 and cn for _, s, _, cn in bad_lim), bad_lim)

        # ---------- Coach 接入 ----------
        r = c.req("GET", "/api/coach/abilities")
        ab = (r.json() or {}).get("listening") or {}
        check("E2E-28", "Coach 听力能力：读取真实 listening_records（样本 7、平均分、全对次数）",
              r.status == 200 and ab.get("sample_count") == 7
              and ab.get("accuracy") == round(row["a"], 1) and ab.get("perfect_count") == row["p"]
              and ab.get("sample_insufficient") is False
              and isinstance(ab.get("mistake_counts"), dict)
              and ab.get("mistake_counts", {}).get("missing", 0) >= 2
              and "已完成 7 次听写" in ab.get("note", ""),
              ab)

        r = c.req("GET", "/api/coach/review")
        rv = r.json() or {}
        litems = [x for x in rv.get("items", []) if x.get("type") == "听力"]
        reasons = " | ".join(x.get("reason", "") for x in litems)
        contents = {x.get("content") for x in litems}
        check("E2E-29", "Coach 复习队列接入听力错题：包含 L003/L005 原文与精确错因标签",
              r.status == 200 and len(litems) == 2
              and "拼写错误（规则判断）" in reasons and "多写" in reasons
              and "I have to get up at six." in contents
              and "Do you want a cup of tea?" in contents
              and all(x.get("type") == "听力" and x.get("count", 0) >= 1 for x in litems),
              {"count": len(litems), "reasons": reasons, "contents": sorted(contents)})

        r_sum = c.req("GET", "/api/coach/summary")
        r_week = c.req("GET", "/api/coach/weekly")
        r_exp = c.req("GET", "/api/coach/export")
        exp_text = (r_exp.json() or {}).get("report", "")
        check("E2E-30", "Coach summary/weekly/export 正常 200，导出报告包含听力评估（真实数据）",
              r_sum.status == 200 and r_week.status == 200 and r_exp.status == 200
              and "听力" in exp_text and "听写" in exp_text,
              {"summary": r_sum.status, "weekly": r_week.status, "export": r_exp.status})

        # ---------- 并发提交 + 并发合成 ----------
        def submit_one(ans):
            cc = R.Client(port)
            cc.cookie = c.cookie
            cc.csrf = c.csrf
            return cc.post("/api/listening/submit", {
                "question_id": "L004", "answer": ans, "rate": "normal", "plays": 1})

        rlist = []
        threads = [threading.Thread(target=lambda: rlist.append(submit_one("She was at the station yesterday.")))
                   for _ in range(6)]
        before_conc = db_counts(db_path)["listening_records"]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        after_conc = db_counts(db_path)["listening_records"]
        conc_ok = all(rr.status == 200 and (rr.json() or {}).get("is_perfect") for rr in rlist) \
            and len(rlist) == 6 and after_conc == before_conc + 6

        audio_results = []
        audio_files_before_conc = set(f for f in os.listdir(ldir) if f.startswith("listen_"))

        def fetch_audio():
            cc = R.Client(port)
            cc.cookie = c.cookie
            rr = cc.req("GET", "/api/listening/audio?qid=L010&rate=normal")
            audio_results.append((rr.status, rr.body[:4], sha256_bytes(rr.body)))

        ath = [threading.Thread(target=fetch_audio) for _ in range(4)]
        for t in ath:
            t.start()
        for t in ath:
            t.join()
        audio_files_after_conc = set(f for f in os.listdir(ldir) if f.startswith("listen_"))
        new_audio_files = sorted(audio_files_after_conc - audio_files_before_conc)
        tmp_left2 = [f for f in os.listdir(ldir) if f.startswith("tmp_listen_")]
        con = sqlite3.connect(db_path)
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        con.close()
        check("E2E-31", "并发 6 次提交全部 200 且无锁死；并发 4 次合成同一音频只生成 1 个缓存文件",
              conc_ok and len(audio_results) == 4
              and all(s == 200 and h == b"RIFF" for s, h, _ in audio_results)
              and len({sha for _, _, sha in audio_results}) == 1
              and len(new_audio_files) == 1 and new_audio_files[0].endswith("_170.wav")
              and not tmp_left2 and integrity == "ok",
              {"conc_records": [before_conc, after_conc],
               "statuses": [x[0] for x in audio_results],
               "new_audio_files": new_audio_files, "tmp": tmp_left2, "integrity": integrity})

        # ---------- 数据库故障注入（独立子进程，临时副本） ----------
        fault_code = r'''
import json, sys, sqlite3
sys.path.insert(0, ".")
import database as db
before = db.get_listening_stats()["total"]
err1 = "none"
try:
    db.add_listening_record(None, "stress", "ref text", "ans", 50, False,
                            1, 0, 0, 0, "normal", 1, {"items": []})
except Exception as e:
    err1 = type(e).__name__
mid1 = db.get_listening_stats()["total"]
err2 = "none"
try:
    # INSERT 已执行 → 序列化错题字段抛 TypeError → 整笔事务必须回滚
    db.add_listening_record("L030", "stress", "Please call me at eight thirty.",
                            "bad", 20, False, 1, 1, 0, 0, "normal", 1, {"items": []},
                            mistake_types=["wrong"], wrong_words=[object()], tips=[])
except Exception as e:
    err2 = type(e).__name__
mid2 = db.get_listening_stats()["total"]
with db.connection() as conn:
    orphan = conn.execute("SELECT COUNT(*) c FROM listening_records WHERE question_id='L030'").fetchone()["c"]
    orphan_m = conn.execute("SELECT COUNT(*) c FROM listening_mistakes WHERE question_id='L030'").fetchone()["c"]
lock_err = "none"
try:
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.rollback()
except Exception as e:
    lock_err = type(e).__name__
rid, _ = db.add_listening_record("L030", "stress", "Please call me at eight thirty.",
                                 "please call me at eight thirty", 100, True, 0, 0, 0, 0,
                                 "normal", 1, {"items": []})
after = db.get_listening_stats()["total"]
with db.connection() as conn:
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
print("FAULT_JSON=" + json.dumps({
    "before": before, "err1": err1, "mid1": mid1, "err2": err2, "mid2": mid2,
    "orphan": orphan, "orphan_m": orphan_m, "lock_err": lock_err,
    "rid": rid, "after": after, "integrity": integrity}, ensure_ascii=False))
'''
        outp = subprocess.run([sys.executable, "-c", fault_code], cwd=sa, env=env,
                              capture_output=True, text=True, timeout=60)
        fj = None
        for line in outp.stdout.splitlines():
            if line.startswith("FAULT_JSON="):
                fj = json.loads(line[len("FAULT_JSON="):])
        check("E2E-32", "数据库故障注入：约束错误/事务中途异常均回滚+连接关闭，随后可立即写入且无残留",
              fj is not None and fj["err1"] != "none" and fj["mid1"] == fj["before"]
              and fj["err2"] == "TypeError" and fj["mid2"] == fj["before"]
              and fj["orphan"] == 0 and fj["orphan_m"] == 0 and fj["lock_err"] == "none"
              and fj["after"] == fj["before"] + 1 and fj["integrity"] == "ok",
              fj or outp.stderr[-500:])

        r = c.post("/api/listening/submit", {
            "question_id": "L006", "answer": "There are a lot of books on the desk.",
            "rate": "normal", "plays": 1})
        jj = r.json() or {}
        check("E2E-33", "故障注入后通过 API 继续正常写入（L006 全对 100 分）",
              r.status == 200 and jj.get("is_perfect") is True and jj.get("score") == 100,
              {"status": r.status, "score": jj.get("score")})

        # ---------- 服务重启后数据持久化 ----------
        counts_before_restart = db_counts(db_path)
        R.stop_server(proc)
        proc = None
        proc = R.start_server(sa, port, env, os.path.join(tmp, "server2.log"))
        c2 = R.Client(port)
        lr2 = c2.login()
        r_hist = c2.req("GET", "/api/listening/history?limit=1")
        stats2 = (r_hist.json() or {}).get("stats") or {}
        r_page = c2.req("GET", "/listening")
        check("E2E-34", "服务重启后重新登录：听力历史统计与记录持久化，/listening 仍可访问",
              lr2.status == 200 and r_page.status == 200
              and stats2.get("total") == counts_before_restart["listening_records"]
              and db_counts(db_path) == counts_before_restart,
              {"stats": stats2, "db": counts_before_restart})

        # ---------- 退出登录 / 重新登录 ----------
        out = c2.post("/api/auth/logout", {})
        r_after_out = c2.req("GET", "/listening")
        r_api_after = c2.req("GET", "/api/listening/quiz")
        c2.login()
        r_quiz_again = c2.req("GET", "/api/listening/quiz")
        check("E2E-35", "退出登录后 /listening → 302、API → 401；重新登录后组卷恢复 200",
              out.status == 200 and r_after_out.status == 302
              and r_api_after.status == 401 and r_quiz_again.status == 200,
              {"logout": out.status, "page": r_after_out.status,
               "api": r_api_after.status, "relogin_quiz": r_quiz_again.status})

        # 临时库最终状态
        final_counts = db_counts(db_path)
        con = sqlite3.connect(db_path)
        integrity2 = con.execute("PRAGMA integrity_check").fetchone()[0]
        con.close()
        check("E2E-36", "临时库最终：听力记录 15 条 / 错题表 4 行 / integrity ok，旧表保持 0 条",
              final_counts["listening_records"] == 15 and final_counts["listening_mistakes"] == 4
              and final_counts["practice_records"] == 0 and final_counts["error_bank"] == 0
              and final_counts["dialogue_sessions"] == 0 and integrity2 == "ok",
              {"counts": final_counts, "integrity": integrity2})

    except Exception as e:
        import traceback
        traceback.print_exc()
        check("E2E-EXC", "端到端测试执行异常", False, repr(e))
    finally:
        R.stop_server(proc)
        shutil.rmtree(tmp, ignore_errors=True)

    real_after = snapshot_real()
    check("E2E-37", "真实数据隔离：测试前后真实 study.db 与 6 个知识库 JSON 哈希完全一致，audio 文件未变",
          real_before["db_sha"] == real_after["db_sha"]
          and real_before["kb"] == real_after["kb"]
          and real_before["audio"] == real_after["audio"]
          and len(real_after["kb"]) == 7,  # 6 个原 KB + listening.json
          {"db_same": real_before["db_sha"] == real_after["db_sha"],
           "kb_same": real_before["kb"] == real_after["kb"],
           "audio_same": real_before["audio"] == real_after["audio"],
           "kb_files": sorted(real_after["kb"].keys())})

    passed = sum(1 for x in CASES if x["ok"])
    total = len(CASES)
    out = {
        "suite": "listening_v11_e2e",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "passed": passed, "total": total, "cases": CASES,
        "real_before": {k: (v if k != "kb" else v) for k, v in real_before.items()},
        "real_after": real_after,
    }
    with open(os.path.join(RESULTS_DIR, "listening_v11_e2e.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n端到端测试结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())