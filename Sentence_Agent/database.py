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
import hashlib
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

STATE_CONFIG = {
    "master_consecutive_correct": 2,
    "hint_used_blocks_mastery": True,
    "review_interval_days": 14,
    "wrong_resets_consecutive": True,
}

MIGRATION_VERSION = "v2_learning_state"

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
    conn.execute("""
        CREATE TABLE IF NOT EXISTS learning_state (
            item_key TEXT PRIMARY KEY,
            mode TEXT NOT NULL DEFAULT 'sentence',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            correct_count INTEGER NOT NULL DEFAULT 0,
            consecutive_correct INTEGER NOT NULL DEFAULT 0,
            hint_used_count INTEGER NOT NULL DEFAULT 0,
            last_result TEXT NOT NULL DEFAULT '',
            last_independent INTEGER NOT NULL DEFAULT 1,
            last_hint_used INTEGER NOT NULL DEFAULT 0,
            last_attempt_at TEXT NOT NULL DEFAULT '',
            mastered INTEGER NOT NULL DEFAULT 0,
            manual_mastered INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT ''
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ignored_items (
            item_key TEXT PRIMARY KEY,
            mode TEXT NOT NULL DEFAULT 'sentence',
            question TEXT NOT NULL DEFAULT '',
            reference TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    _run_migrations(conn)


def _run_migrations(conn):
    row = conn.execute(
        "SELECT version FROM schema_migrations WHERE version=?",
        (MIGRATION_VERSION,)).fetchone()
    if row:
        return
    _backfill_learning_state(conn)
    conn.execute(
        "INSERT OR REPLACE INTO schema_migrations (version, applied_at) VALUES (?,?)",
        (MIGRATION_VERSION, datetime.now().isoformat(timespec="seconds")))
    conn.commit()


def make_item_key(mode="sentence", item_id=None, reference="", question=""):
    """生成稳定题目键：优先使用题库 ID，缺失时回退规范文本哈希。"""
    if item_id:
        return str(item_id).strip()
    norm_ref = " ".join((reference or "").strip().lower().split())
    norm_q = " ".join((question or "").strip().split())
    seed = norm_ref or norm_q or "empty"
    digest = hashlib.sha1(f"{mode}|{seed}".encode("utf-8")).hexdigest()[:16]
    return f"text:{digest}"


def _extract_detail_dict(raw):
    if isinstance(raw, dict):
        return dict(raw)
    if not raw or not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _apply_state_event(conn, item_key, mode, is_correct, independent,
                       hint_used, when, manual=False, force_mastered=False):
    row = conn.execute(
        "SELECT * FROM learning_state WHERE item_key=?", (item_key,)).fetchone()
    attempt_count = (row["attempt_count"] if row else 0) + 1
    correct_count = (row["correct_count"] if row else 0) + (1 if is_correct else 0)
    hint_used_count = (row["hint_used_count"] if row else 0) + (1 if hint_used else 0)
    prev_consec = row["consecutive_correct"] if row else 0
    prev_manual = row["manual_mastered"] if row else 0

    if is_correct:
        if hint_used and STATE_CONFIG["hint_used_blocks_mastery"]:
            consecutive = 0
        else:
            consecutive = prev_consec + 1
    elif STATE_CONFIG["wrong_resets_consecutive"]:
        consecutive = 0
    else:
        consecutive = prev_consec

    manual_mastered = 1 if (manual or prev_manual) else 0
    if manual or force_mastered:
        mastered = 1
    elif not is_correct:
        mastered = 0
        manual_mastered = 0
    elif consecutive >= STATE_CONFIG["master_consecutive_correct"]:
        mastered = 1
    elif row and row["mastered"] == 1:
        mastered = 1
    else:
        mastered = 0

    conn.execute("""
        INSERT INTO learning_state
        (item_key, mode, attempt_count, correct_count, consecutive_correct,
         hint_used_count, last_result, last_independent, last_hint_used,
         last_attempt_at, mastered, manual_mastered, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(item_key) DO UPDATE SET
            mode=excluded.mode,
            attempt_count=excluded.attempt_count,
            correct_count=excluded.correct_count,
            consecutive_correct=excluded.consecutive_correct,
            hint_used_count=excluded.hint_used_count,
            last_result=excluded.last_result,
            last_independent=excluded.last_independent,
            last_hint_used=excluded.last_hint_used,
            last_attempt_at=excluded.last_attempt_at,
            mastered=excluded.mastered,
            manual_mastered=excluded.manual_mastered,
            updated_at=excluded.updated_at
    """, (
        item_key, mode, attempt_count, correct_count, consecutive,
        hint_used_count, "correct" if is_correct else "wrong",
        1 if independent else 0, 1 if hint_used else 0, when,
        mastered, manual_mastered, when,
    ))
    return {
        "item_key": item_key,
        "attempt_count": attempt_count,
        "correct_count": correct_count,
        "consecutive_correct": consecutive,
        "hint_used_count": hint_used_count,
        "last_result": "correct" if is_correct else "wrong",
        "mastered": mastered,
        "manual_mastered": manual_mastered,
        "last_attempt_at": when,
    }


def _backfill_learning_state(conn):
    """从既有 practice_records / error_bank 幂等回填 learning_state。"""
    recs = conn.execute(
        "SELECT * FROM practice_records ORDER BY id ASC"
    ).fetchall()
    for rec in recs:
        detail = _extract_detail_dict(rec["detail"])
        key = make_item_key(
            mode=rec["mode"] or "sentence",
            item_id=detail.get("item_key"),
            reference=rec["reference"] or rec["correct_answer"] or "",
            question=rec["question"] or "",
        )
        _apply_state_event(
            conn,
            item_key=key,
            mode=rec["mode"] or "sentence",
            is_correct=bool(rec["is_correct"]),
            independent=bool(rec["independent"]),
            hint_used=bool(detail.get("hint_used", False)),
            when=rec["date"] or "",
        )

    err_rows = conn.execute(
        "SELECT * FROM error_bank ORDER BY id ASC"
    ).fetchall()
    for err in err_rows:
        key = make_item_key(
            mode="sentence",
            reference=err["reference"] or err["correct_answer"] or "",
            question=err["question"] or "",
        )
        state = conn.execute(
            "SELECT * FROM learning_state WHERE item_key=?", (key,)).fetchone()
        if err["mastered"] == 1:
            if state:
                conn.execute(
                    "UPDATE learning_state SET mastered=1, manual_mastered=1, "
                    "last_attempt_at=CASE WHEN last_attempt_at='' THEN ? ELSE last_attempt_at END, "
                    "updated_at=? WHERE item_key=?",
                    (err["last_reviewed"] or err["date"] or "",
                     err["last_reviewed"] or err["date"] or "", key))
            else:
                conn.execute("""
                    INSERT INTO learning_state
                    (item_key, mode, attempt_count, correct_count, consecutive_correct,
                     hint_used_count, last_result, last_independent, last_hint_used,
                     last_attempt_at, mastered, manual_mastered, updated_at)
                    VALUES (?, 'sentence', 1, 1, 1, 0, 'correct', 1, 0, ?, 1, 1, ?)
                """, (key, err["last_reviewed"] or err["date"] or "",
                      err["last_reviewed"] or err["date"] or ""))
        elif not state:
            conn.execute("""
                INSERT INTO learning_state
                (item_key, mode, attempt_count, correct_count, consecutive_correct,
                 hint_used_count, last_result, last_independent, last_hint_used,
                 last_attempt_at, mastered, manual_mastered, updated_at)
                VALUES (?, 'sentence', 1, 0, 0, 0, 'wrong', 1, 0, ?, 0, 0, ?)
            """, (key, err["date"] or "", err["date"] or ""))


def derive_learning_status(state, has_pending_error=False, now=None):
    """根据 learning_state 行推导五类学习状态。"""
    if not state or state.get("attempt_count", 0) <= 0:
        return "unseen"
    if state.get("manual_mastered") == 1:
        return "mastered"
    if has_pending_error or state.get("last_result") == "wrong":
        return "review"
    if state.get("mastered") == 1:
        last_at = state.get("last_attempt_at") or ""
        interval = STATE_CONFIG["review_interval_days"]
        if interval and last_at:
            try:
                last_dt = datetime.fromisoformat(last_at[:19])
                ref_now = now or datetime.now()
                if ref_now - last_dt >= timedelta(days=interval):
                    return "review"
            except ValueError:
                pass
        return "mastered"
    if state.get("last_result") == "correct":
        return "learning"
    return "learned"


def get_learning_states(mode=None):
    """返回 {item_key: state_dict}，附带推导后的 status 字段。"""
    with connection() as conn:
        sql = "SELECT * FROM learning_state"
        params = ()
        if mode:
            sql += " WHERE mode=?"
            params = (mode,)
        rows = conn.execute(sql, params).fetchall()
    return {r["item_key"]: {**dict(r), "status": derive_learning_status(dict(r))} for r in rows}


def get_learning_state(item_key):
    with connection() as conn:
        row = conn.execute(
            "SELECT * FROM learning_state WHERE item_key=?", (item_key,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["status"] = derive_learning_status(d)
    return d


# ---------------------------------------------------------------------------
# 错题去重与“以后不再学习”
# ---------------------------------------------------------------------------
def _normalize_error_part(value):
    return " ".join((value or "").strip().lower().split())


def _error_identity(reference, question):
    return (
        _normalize_error_part(reference),
        _normalize_error_part(question),
    )


def _row_error_identity(row):
    return _error_identity(
        row["reference"] or row["correct_answer"] or "",
        row["question"] or "",
    )


def _ignored_identities(conn):
    rows = conn.execute(
        "SELECT reference, question FROM ignored_items"
    ).fetchall()
    return {
        _error_identity(row["reference"], row["question"])
        for row in rows
    }


def _is_ignored(conn, reference, question):
    return _error_identity(reference, question) in _ignored_identities(conn)


def get_ignored_items():
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM ignored_items ORDER BY created_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def _pending_duplicate_ids(conn, row):
    target = _row_error_identity(row)
    rows = conn.execute(
        "SELECT id, question, reference, correct_answer "
        "FROM error_bank WHERE mastered=0 ORDER BY id DESC"
    ).fetchall()
    return [
        duplicate["id"]
        for duplicate in rows
        if _row_error_identity(duplicate) == target
    ]


# ---------------------------------------------------------------------------
# 造句训练记录
# ---------------------------------------------------------------------------
def add_record(mode, question, reference, user_answer, correct_answer,
               is_correct, error_types, error_reason, independent, mastery,
               detail=None, item_id=None, hint_used=False):
    """写入一条练习记录；答错时在同一事务内写入错题库。

    两条 INSERT 共用一个事务：要么都成功提交，要么整体回滚；
    任何异常都会回滚并关闭连接，不会残留写锁（K-02）。
    """
    now = datetime.now().isoformat(timespec="seconds")
    detail_data = _extract_detail_dict(detail)
    item_key = make_item_key(
        mode=mode,
        item_id=item_id or detail_data.get("item_key"),
        reference=reference or correct_answer or "",
        question=question,
    )
    detail_data["item_key"] = item_key
    detail_data["hint_used"] = bool(hint_used)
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
            json.dumps(detail_data, ensure_ascii=False),
        ))
        record_id = cur.lastrowid

        if not is_correct:
            ignored_error = _is_ignored(
                conn, reference or correct_answer or "", question
            )
            conn.execute("""
                INSERT INTO error_bank
                (date, question, reference, user_answer, correct_answer,
                 error_types, error_reason, mastery, mastered)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (
                now, question, reference, user_answer, correct_answer,
                json.dumps(error_types, ensure_ascii=False),
                error_reason, mastery, 1 if ignored_error else 0,
            ))
        _apply_state_event(
            conn,
            item_key=item_key,
            mode=mode,
            is_correct=bool(is_correct),
            independent=bool(independent),
            hint_used=bool(hint_used),
            when=now,
        )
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
            "SELECT * FROM error_bank WHERE mastered=0 ORDER BY id DESC"
        ).fetchall()
        ignored = _ignored_identities(conn)
    pending = [
        dict(row) for row in rows
        if _row_error_identity(row) not in ignored
    ]
    return pending if limit is None else pending[:limit]


def get_error_bank_unique(limit=200):
    """按“正确句型 + 意思”合并重复错题，保留最新一条作为操作代表。"""
    rows = get_error_bank(limit=None)
    result = []
    seen = set()
    for row in rows:
        identity = _row_error_identity(row)
        if identity in seen:
            continue
        seen.add(identity)
        result.append(row)
        if limit is not None and len(result) >= limit:
            break
    return result


def mark_reviewed(error_id):
    """标记错题已掌握，返回是否命中该错题。

    标记后该错题不再出现在「错题复习」列表，但仍保留在 error_bank 中作为历史。
    """
    now = datetime.now().isoformat(timespec="seconds")
    with connection() as conn:
        row = conn.execute(
            "SELECT id, question, reference, correct_answer, mastered "
            "FROM error_bank WHERE id=?",
            (error_id,)).fetchone()
        if not row:
            return False
        targets = (
            _pending_duplicate_ids(conn, row)
            if int(row["mastered"] or 0) == 0
            else []
        ) or [error_id]
        updated = 0
        for target_id in targets:
            cur = conn.execute(
                "UPDATE error_bank SET review_count = review_count + 1, "
                "last_reviewed = ?, mastered = 1 WHERE id = ?",
                (now, target_id))
            updated += cur.rowcount
        if updated > 0:
            key = make_item_key(
                mode="sentence",
                reference=row["reference"] or row["correct_answer"] or "",
                question=row["question"] or "",
            )
            _apply_state_event(
                conn,
                item_key=key,
                mode="sentence",
                is_correct=True,
                independent=True,
                hint_used=False,
                when=now,
                manual=True,
                force_mastered=True,
            )
        return updated > 0


def ignore_error(error_id, item_id=None):
    """将一组重复错题标记为“不用学”，以后不再进入错题与选句候选。"""
    now = datetime.now().isoformat(timespec="seconds")
    with connection() as conn:
        row = conn.execute(
            "SELECT id, question, reference, correct_answer, mastered "
            "FROM error_bank WHERE id=?",
            (error_id,)).fetchone()
        if not row:
            return False
        reference = row["reference"] or row["correct_answer"] or ""
        question = row["question"] or ""
        item_key = make_item_key(
            mode="sentence",
            item_id=item_id,
            reference=reference,
            question=question,
        )
        conn.execute("""
            INSERT OR REPLACE INTO ignored_items
            (item_key, mode, question, reference, created_at)
            VALUES (?, 'sentence', ?, ?, ?)
        """, (item_key, question, reference, now))
        targets = _pending_duplicate_ids(conn, row) or [error_id]
        for target_id in targets:
            conn.execute(
                "UPDATE error_bank SET mastered=1, last_reviewed=? WHERE id=?",
                (now, target_id))
        return True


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
