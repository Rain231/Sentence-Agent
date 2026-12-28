# -*- coding: utf-8 -*-
"""
学习记录数据库（SQLite）
========================
保存每次训练记录，建立错题数据库，保证数据长期保存。

连接与事务约定（V1.0.1 修复 K-02）：
- 所有读写统一通过 `connection()` 上下文管理器：
    * 正常结束 → commit
    * 任何异常（含 BaseException）→ rollback
    * 无论成功失败 → finally 中 close()，绝不会把未提交的写事务留在连接上
- `get_db()` 仅保留给外部/旧代码做原始连接用，内部代码一律用 `connection()`。
- 开启 WAL + busy_timeout，配合短事务降低并发写入时的锁冲突；
  但锁冲突的根治靠「异常必回滚、连接必关闭」，而不是调大超时。
"""

import os
import sqlite3
import json
import threading
from contextlib import contextmanager
from datetime import datetime

_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "study.db")

# 单次等待写锁的最长时间（秒）与 SQLite 内部 busy_timeout（毫秒）
DB_TIMEOUT = 10.0
DB_BUSY_TIMEOUT_MS = 5000

_SCHEMA_LOCK = threading.Lock()
_schema_ready = False


@contextmanager
def connection():
    """数据库连接上下文管理器：提交/回滚 + 必定关闭。

    用法：
        with connection() as conn:
            conn.execute(...)   # 正常退出自动 commit
                                # 抛异常自动 rollback 并重新抛出
    """
    conn = sqlite3.connect(_DB_PATH, timeout=DB_TIMEOUT)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout = %d" % DB_BUSY_TIMEOUT_MS)
        _ensure_schema(conn)
        yield conn
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def get_db():
    """获取原始数据库连接（自动建表）。

    注意：调用方必须保证 close()。新代码请优先使用 `connection()` 上下文管理器，
    这样即使执行 SQL 抛异常，连接也会被回滚并关闭（K-02）。
    """
    conn = sqlite3.connect(_DB_PATH, timeout=DB_TIMEOUT)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = %d" % DB_BUSY_TIMEOUT_MS)
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn):
    """进程内只初始化一次表结构，避免每个连接都执行 DDL。"""
    global _schema_ready
    if _schema_ready:
        return
    with _SCHEMA_LOCK:
        if _schema_ready:
            return
        _init_schema(conn)
        _schema_ready = True


def _init_schema(conn):
    # WAL：读写并发更好；切换失败（如文件系统不支持）不阻塞启动
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "wal":
            conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    conn.execute("""
        CREATE TABLE IF NOT EXISTS practice_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            mode TEXT NOT NULL,           -- sentence / word / translation / grammar
            question TEXT NOT NULL,       -- 中文题目或单词
            reference TEXT,               -- 参考答案（英文）
            user_answer TEXT,             -- 用户回答
            correct_answer TEXT,          -- 正确答案
            is_correct INTEGER,           -- 是否完全正确 0/1
            error_types TEXT,             -- 错误类型 JSON 数组
            error_reason TEXT,            -- 错误原因说明
            independent INTEGER,          -- 是否独立完成 0/1
            mastery TEXT,                 -- 掌握程度：已掌握/部分掌握/未掌握
            detail TEXT                   -- 额外详情 JSON
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS error_bank (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            question TEXT NOT NULL,
            reference TEXT,
            user_answer TEXT,
            correct_answer TEXT,
            error_types TEXT,
            error_reason TEXT,
            mastery TEXT,
            review_count INTEGER DEFAULT 0,
            mastered INTEGER DEFAULT 0,
            last_reviewed TEXT
        )
    """)
    # V1.x 迁移：旧库的 error_bank 没有 mastered 字段；补一列并默认当作待复习。
    try:
        conn.execute("ALTER TABLE error_bank ADD COLUMN mastered INTEGER DEFAULT 0")
    except sqlite3.OperationalError as e:
        if "duplicate column name" not in str(e).lower():
            raise
    # 口语陪练对话会话表
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dialogue_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            scene TEXT NOT NULL,
            level INTEGER NOT NULL,
            ended INTEGER DEFAULT 0,       -- 0 进行中，1 已结束
            suggestion TEXT                -- 本次学习建议
        )
    """)
    # 口语陪练对话明细表
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dialogue_turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            seq INTEGER NOT NULL,
            ai_question TEXT,              -- AI 提问
            user_text TEXT,                -- 用户回答（语音识别文本/文字输入）
            ai_reply TEXT,                 -- AI 回复
            correction TEXT,               -- AI 标准表达（纠错）
            error_notes TEXT,              -- 语法错误说明
            new_words TEXT,                -- 生词 JSON 数组
            not_understood INTEGER DEFAULT 0,  -- 用户是否表示听不懂
            level INTEGER
        )
    """)
    # 薄弱知识点同步表（不覆盖原始知识库，独立存储）
    conn.execute("""
        CREATE TABLE IF NOT EXISTS weak_points (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            point TEXT NOT NULL,
            source_scene TEXT,
            count INTEGER DEFAULT 1
        )
    """)
    # 听力听写成绩表（V1.1 Listening Agent V1.0 新增；CREATE IF NOT EXISTS 幂等，不动旧表）
    conn.execute("""
        CREATE TABLE IF NOT EXISTS listening_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            question_id TEXT NOT NULL,
            focus TEXT,
            ref_text TEXT NOT NULL,
            user_text TEXT NOT NULL,
            score INTEGER NOT NULL,
            is_perfect INTEGER NOT NULL,
            missing_count INTEGER DEFAULT 0,
            wrong_count INTEGER DEFAULT 0,
            spelling_count INTEGER DEFAULT 0,
            extra_count INTEGER DEFAULT 0,
            rate TEXT,
            plays INTEGER DEFAULT 0,
            detail TEXT
        )
    """)
    # 听力错题表（复习队列来源；每题一行，重复答错累加 review_count）
    conn.execute("""
        CREATE TABLE IF NOT EXISTS listening_mistakes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            question_id TEXT NOT NULL UNIQUE,
            ref_text TEXT NOT NULL,
            focus TEXT,
            mistake_types TEXT,
            wrong_words TEXT,
            tips TEXT,
            review_count INTEGER DEFAULT 0,
            last_reviewed TEXT,
            mastered INTEGER DEFAULT 0
        )
    """)
    conn.commit()


# ---------------------------------------------------------------------------
# 造句训练记录
# ---------------------------------------------------------------------------
def add_record(mode, question, reference, user_answer, correct_answer,
               is_correct, error_types, error_reason, independent, mastery,
               detail=None):
    """写入一条练习记录；答错时在同一事务内写入错题库。

    两条 INSERT 共用一个事务：要么都成功提交，要么整体回滚；
    任何异常都会回滚并关闭连接，不会残留写锁（K-02）。
    """
    now = datetime.now().isoformat(timespec="seconds")
    with connection() as conn:
        cur = conn.execute("""
            INSERT INTO practice_records
            (date, mode, question, reference, user_answer, correct_answer,
             is_correct, error_types, error_reason, independent, mastery, detail)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            now, mode, question, reference, user_answer, correct_answer,
            1 if is_correct else 0,
            json.dumps(error_types, ensure_ascii=False),
            error_reason, 1 if independent else 0, mastery,
            json.dumps(detail, ensure_ascii=False) if detail else None,
        ))
        record_id = cur.lastrowid

        if not is_correct:
            conn.execute("""
                INSERT INTO error_bank
                (date, question, reference, user_answer, correct_answer,
                 error_types, error_reason, mastery)
                VALUES (?,?,?,?,?,?,?,?)
            """, (
                now, question, reference, user_answer, correct_answer,
                json.dumps(error_types, ensure_ascii=False),
                error_reason, mastery,
            ))
    return record_id


def get_records(limit=100):
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM practice_records ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_error_bank(limit=100):
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM error_bank WHERE mastered=0 ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def mark_reviewed(error_id):
    """标记错题已掌握，返回是否命中该错题。

    标记后该错题不再出现在「错题复习」列表，但仍保留在 error_bank 中作为历史。
    """
    with connection() as conn:
        cur = conn.execute(
            "UPDATE error_bank SET review_count = review_count + 1, "
            "last_reviewed = ?, mastered = 1 WHERE id = ?",
            (datetime.now().isoformat(timespec="seconds"), error_id))
        return cur.rowcount > 0


def get_stats():
    with connection() as conn:
        total = conn.execute("SELECT COUNT(*) c FROM practice_records").fetchone()["c"]
        correct = conn.execute(
            "SELECT COUNT(*) c FROM practice_records WHERE is_correct=1").fetchone()["c"]
        errors = conn.execute(
            "SELECT COUNT(*) c FROM error_bank").fetchone()["c"]
        type_rows = conn.execute("""
            SELECT error_types FROM practice_records WHERE error_types != '[]'
        """).fetchall()
        day_rows = conn.execute("SELECT date FROM practice_records").fetchall()

    type_dist = {}
    for r in type_rows:
        try:
            for t in json.loads(r["error_types"]):
                type_dist[t] = type_dist.get(t, 0) + 1
        except Exception:
            pass

    daily = {}
    for r in day_rows:
        d = (r["date"] or "")[:10]
        if d:
            daily[d] = daily.get(d, 0) + 1

    return {
        "total": total,
        "correct": correct,
        "wrong": total - correct,
        "error_bank_count": errors,
        "accuracy": round(correct / total * 100, 1) if total else 0,
        "error_type_dist": dict(sorted(type_dist.items(), key=lambda x: -x[1])),
        "daily": dict(sorted(daily.items())),
    }


def _get_mode_from_records():
    """获取最近答错的题目，用于选题优先级。"""
    with connection() as conn:
        rows = conn.execute("""
            SELECT question, reference, error_types FROM error_bank
            ORDER BY id DESC LIMIT 50
        """).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 口语陪练相关
# ---------------------------------------------------------------------------

def create_session(scene, level):
    with connection() as conn:
        cur = conn.execute(
            "INSERT INTO dialogue_sessions (date, scene, level) VALUES (?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), scene, level))
        sid = cur.lastrowid
    return sid


def add_turn(session_id, seq, ai_question, user_text, ai_reply,
             correction, error_notes, new_words, not_understood, level):
    with connection() as conn:
        conn.execute("""
            INSERT INTO dialogue_turns
            (session_id, seq, ai_question, user_text, ai_reply, correction,
             error_notes, new_words, not_understood, level)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (session_id, seq, ai_question, user_text, ai_reply, correction,
              error_notes, json.dumps(new_words, ensure_ascii=False),
              1 if not_understood else 0, level))


def end_session(session_id, suggestion):
    with connection() as conn:
        cur = conn.execute(
            "UPDATE dialogue_sessions SET ended=1, suggestion=? WHERE id=?",
            (suggestion, session_id))
        return cur.rowcount > 0


def get_session(session_id):
    with connection() as conn:
        s = conn.execute(
            "SELECT * FROM dialogue_sessions WHERE id=?", (session_id,)).fetchone()
        turns = conn.execute(
            "SELECT * FROM dialogue_turns WHERE session_id=? ORDER BY seq",
            (session_id,)).fetchall()
    if not s:
        return None
    result = dict(s)
    result["turns"] = [dict(t) for t in turns]
    return result


def list_sessions(limit=50):
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM dialogue_sessions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def update_session_level(session_id, level):
    """更新当前对话会话的难度等级。"""
    with connection() as conn:
        conn.execute("UPDATE dialogue_sessions SET level=? WHERE id=?",
                     (level, session_id))


def add_weak_point(point, scene):
    now = datetime.now().isoformat(timespec="seconds")
    with connection() as conn:
        row = conn.execute(
            "SELECT id, count FROM weak_points WHERE point=? AND source_scene=?",
            (point, scene)).fetchone()
        if row:
            conn.execute("UPDATE weak_points SET count=count+1, date=? WHERE id=?",
                         (now, row["id"]))
        else:
            conn.execute(
                "INSERT INTO weak_points (date, point, source_scene, count) VALUES (?,?,?,1)",
                (now, point, scene))


def get_weak_points(limit=30):
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM weak_points ORDER BY count DESC, id DESC LIMIT ?",
            (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_dialogue_stats():
    with connection() as conn:
        total_sessions = conn.execute(
            "SELECT COUNT(*) c FROM dialogue_sessions WHERE ended=1").fetchone()["c"]
        total_turns = conn.execute(
            "SELECT COUNT(*) c FROM dialogue_turns").fetchone()["c"]
        total_corrections = conn.execute(
            "SELECT COUNT(*) c FROM dialogue_turns WHERE correction != ''").fetchone()["c"]
        total_not_understood = conn.execute(
            "SELECT COUNT(*) c FROM dialogue_turns WHERE not_understood=1").fetchone()["c"]
    return {
        "total_sessions": total_sessions,
        "total_turns": total_turns,
        "total_corrections": total_corrections,
        "total_not_understood": total_not_understood,
    }


# ---------------------------------------------------------------------------
# 听力听写相关（V1.1 Listening Agent V1.0）
# ---------------------------------------------------------------------------
def add_listening_record(question_id, focus, ref_text, user_text, score, is_perfect,
                         missing_count, wrong_count, spelling_count, extra_count,
                         rate, plays, detail,
                         mistake_types=None, wrong_words=None, tips=None):
    """写入一条听力成绩；答错时在同一事务内 upsert 听力错题（K-02 事务机制）。

    返回 (record_id, mistake_id_or_None)。
    """
    now = datetime.now().isoformat(timespec="seconds")
    with connection() as conn:
        cur = conn.execute("""
            INSERT INTO listening_records
            (date, question_id, focus, ref_text, user_text, score, is_perfect,
             missing_count, wrong_count, spelling_count, extra_count,
             rate, plays, detail)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            now, question_id, focus, ref_text, user_text, int(score),
            1 if is_perfect else 0, int(missing_count), int(wrong_count),
            int(spelling_count), int(extra_count), rate, int(plays),
            json.dumps(detail, ensure_ascii=False) if not isinstance(detail, str) else detail,
        ))
        record_id = cur.lastrowid

        row = conn.execute(
            "SELECT id FROM listening_mistakes WHERE question_id=?",
            (question_id,)).fetchone()
        mistake_id = None
        if not is_perfect:
            mt = json.dumps(mistake_types or [], ensure_ascii=False)
            ww = json.dumps(wrong_words or [], ensure_ascii=False)
            tp = json.dumps(tips or [], ensure_ascii=False)
            if row:
                conn.execute("""
                    UPDATE listening_mistakes
                    SET date=?, ref_text=?, focus=?, mistake_types=?, wrong_words=?,
                        tips=?, review_count=review_count+1, mastered=0
                    WHERE id=?
                """, (now, ref_text, focus, mt, ww, tp, row["id"]))
                mistake_id = row["id"]
            else:
                mcur = conn.execute("""
                    INSERT INTO listening_mistakes
                    (date, question_id, ref_text, focus, mistake_types, wrong_words,
                     tips, review_count, mastered)
                    VALUES (?,?,?,?,?,?,?,1,0)
                """, (now, question_id, ref_text, focus, mt, ww, tp))
                mistake_id = mcur.lastrowid
        elif row:
            # 答对：若在待复习中，标记已掌握并累加复习次数
            conn.execute("""
                UPDATE listening_mistakes
                SET review_count=review_count+1, last_reviewed=?, mastered=1
                WHERE id=?
            """, (now, row["id"]))
            mistake_id = row["id"]
    return record_id, mistake_id


def get_listening_history(limit=20):
    with connection() as conn:
        rows = conn.execute("""
            SELECT id, date, question_id, focus, ref_text, user_text, score,
                   is_perfect, missing_count, wrong_count, spelling_count,
                   extra_count, rate, plays
            FROM listening_records ORDER BY id DESC LIMIT ?
        """, (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_listening_stats():
    with connection() as conn:
        row = conn.execute("""
            SELECT COUNT(*) c, AVG(score) avg_score,
                   COALESCE(SUM(is_perfect=1), 0) perfect
            FROM listening_records
        """).fetchone()
    total = row["c"]
    return {
        "total": total,
        "avg_score": round(row["avg_score"], 1) if total and row["avg_score"] is not None else None,
        "perfect_count": row["perfect"] or 0,
        "perfect_rate": round((row["perfect"] or 0) / total * 100, 1) if total else None,
    }


def get_listening_mistakes(limit=50, only_pending=True):
    with connection() as conn:
        sql = "SELECT * FROM listening_mistakes"
        if only_pending:
            sql += " WHERE mastered=0"
        sql += " ORDER BY review_count DESC, date DESC, id DESC LIMIT ?"
        rows = conn.execute(sql, (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("mistake_types", "wrong_words", "tips"):
            try:
                d[k] = json.loads(d[k] or "[]")
            except Exception:
                d[k] = []
        out.append(d)
    return out


def mark_listening_mistake_reviewed(mistake_id):
    now = datetime.now().isoformat(timespec="seconds")
    with connection() as conn:
        cur = conn.execute(
            "UPDATE listening_mistakes SET mastered=1, last_reviewed=?, "
            "review_count=review_count+1 WHERE id=?", (now, mistake_id))
        return cur.rowcount > 0


def get_recent_listening_question_ids(limit=20):
    with connection() as conn:
        rows = conn.execute(
            "SELECT question_id FROM listening_records ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()
    return [r["question_id"] for r in rows]


if __name__ == "__main__":
    print("数据库路径：", _DB_PATH)
    print("统计：", get_stats())
