# -*- coding: utf-8 -*-
"""
K-02 数据库故障注入测试（只在独立临时副本上运行，绝不指向真实 study.db）。

用法：
    python3 tests/db_fault_injection_v101.py <临时Sentence_Agent目录> <结果json路径>

测试项：
  F1 异常写入（mode=None 违反 NOT NULL）→ 抛异常后立即正常写入成功，且不等待锁超时
  F2 连续 25 轮「异常写入 + 正常写入」交替 → 全部正常写入成功，总耗时 < 5 秒
  F3 with connection(): 写入后抛异常 → 自动回滚，数据不落库
  F4 同一事务两条 INSERT 第二条失败 → 第一条一起回滚（无半截记录）
  F5 并发：正常写入线程 + 注入异常线程同时跑 → 无 database is locked，计数准确
  F6 文件描述符：lsof 查看无残留 study.db 连接句柄
  F7 PRAGMA integrity_check = ok
"""
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime


def lsof_db_handles():
    """返回当前进程打开的、路径以 study.db 结尾的 fd 数量。"""
    try:
        out = subprocess.run(["lsof", "-p", str(os.getpid()), "-Fn"],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception as e:  # pragma: no cover
        return -1, str(e)
    hits = [ln for ln in out.splitlines()
            if ln.startswith("n") and ln.strip().endswith("study.db")]
    return len(hits), "\n".join(hits)


def main():
    if len(sys.argv) < 2:
        print("用法: python3 db_fault_injection_v101.py <临时Sentence_Agent目录> [结果json]")
        sys.exit(2)
    sa_dir = os.path.abspath(sys.argv[1])
    result_path = sys.argv[2] if len(sys.argv) > 2 else None

    if not os.path.isfile(os.path.join(sa_dir, "database.py")):
        print("目录无效：", sa_dir)
        sys.exit(2)

    sys.path.insert(0, sa_dir)
    import database as db  # noqa: E402

    real_db = "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent/study.db"
    db_path = os.path.abspath(db._DB_PATH)
    assert db_path.startswith(sa_dir + os.sep), f"拒绝运行：数据库不在临时目录 {db_path}"
    assert db_path != real_db, "拒绝运行：指向真实数据库"

    cases = []

    def rec(cid, name, ok, detail=""):
        cases.append({"id": cid, "name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        print(("[PASS] " if ok else "[FAIL] ") + f"{cid} {name}" + ("" if ok else f" -> {detail}"))

    def normal_write(tag="ok"):
        return db.add_record(
            mode="sentence", question=f"测试题 {tag}", reference="She drinks milk.",
            user_answer="She drinks milk.", correct_answer="She drinks milk.",
            is_correct=True, error_types=[], error_reason="", independent=True,
            mastery="已掌握", detail={"tag": tag})

    def bad_write():
        return db.add_record(
            mode=None, question="非法字段", reference="", user_answer="x",
            correct_answer="", is_correct=True, error_types=[], error_reason="",
            independent=True, mastery="已掌握")

    print("临时库路径:", db_path)
    print("数据库文件大小:", os.path.getsize(db_path) if os.path.exists(db_path) else "不存在")
    base_count = len(db.get_records(10000))
    print("初始记录数:", base_count)

    # ---- F1: 单次异常写入后立即正常写入 ----
    t0 = time.monotonic()
    raised = False
    err_type = ""
    try:
        bad_write()
    except sqlite3.Error as e:
        raised = True
        err_type = type(e).__name__
    t_bad = time.monotonic() - t0
    t1 = time.monotonic()
    w1_ok = False
    w1_err = ""
    try:
        normal_write("f1")
        w1_ok = True
    except Exception as e:
        w1_err = f"{type(e).__name__}: {e}"
    t_good = time.monotonic() - t1
    rec("F1", "异常写入(mode=None)抛错后立即正常写入成功",
        raised and w1_ok and t_good < 0.5,
        f"raised={raised}({err_type}, {t_bad:.3f}s), normal_ok={w1_ok} ({t_good:.3f}s) {w1_err}")

    # ---- F2: 25 轮异常+正常交替 ----
    n_rounds = 25
    before = len(db.get_records(10000))
    t0 = time.monotonic()
    ok_cnt = 0
    fail_detail = ""
    for i in range(n_rounds):
        try:
            bad_write()
        except sqlite3.Error:
            pass
        try:
            normal_write(f"loop{i}")
            ok_cnt += 1
        except Exception as e:
            fail_detail = f"round {i}: {type(e).__name__}: {e}"
            break
    elapsed = time.monotonic() - t0
    after = len(db.get_records(10000))
    rec("F2", f"{n_rounds} 轮异常+正常交替写入全部成功",
        ok_cnt == n_rounds and (after - before) == n_rounds and elapsed < 5.0,
        f"ok={ok_cnt}/{n_rounds}, 新增记录={after - before}, 总耗时={elapsed:.3f}s {fail_detail}")

    # ---- F3: 上下文内主动抛错 → 回滚 ----
    before = len(db.get_records(10000))
    propagated = False
    try:
        with db.connection() as conn:
            conn.execute(
                "INSERT INTO practice_records (date, mode, question) VALUES (?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), "sentence", "将回滚的记录"))
            raise RuntimeError("模拟业务异常")
    except RuntimeError:
        propagated = True
    after = len(db.get_records(10000))
    rec("F3", "with connection(): 写入后抛异常自动回滚",
        propagated and after == before, f"propagated={propagated}, 记录数 {before}->{after}")

    # ---- F4: 两表写入第二条失败 → 第一条回滚 ----
    before_p = len(db.get_records(10000))
    before_e = len(db.get_error_bank(1000))
    failed = False
    try:
        with db.connection() as conn:
            conn.execute(
                "INSERT INTO practice_records (date, mode, question) VALUES (?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), "sentence", "第一条应回滚"))
            conn.execute(
                "INSERT INTO error_bank (date, question) VALUES (?,?)",
                (datetime.now().isoformat(timespec="seconds"), None))  # question NOT NULL
    except sqlite3.Error:
        failed = True
    after_p = len(db.get_records(10000))
    after_e = len(db.get_error_bank(1000))
    rec("F4", "同一事务两条 INSERT 第二条失败 → 第一条一起回滚",
        failed and after_p == before_p and after_e == before_e,
        f"failed={failed}, practice {before_p}->{after_p}, error_bank {before_e}->{after_e}")

    # ---- F5: 并发写入 + 并发异常注入 ----
    before = len(db.get_records(10000))
    n_threads, per_thread = 8, 10
    results = {"ok": 0, "locked": 0, "errors": []}
    lock = threading.Lock()

    def worker(tid):
        for i in range(per_thread):
            try:
                if tid == 0:
                    try:
                        bad_write()
                    except sqlite3.Error:
                        pass
                normal_write(f"t{tid}-{i}")
                with lock:
                    results["ok"] += 1
            except sqlite3.Error as e:
                with lock:
                    if "locked" in str(e).lower():
                        results["locked"] += 1
                    results["errors"].append(f"t{tid}-{i}: {type(e).__name__}: {e}")

    t0 = time.monotonic()
    threads = [threading.Thread(target=worker, args=(t,)) for t in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    conc_elapsed = time.monotonic() - t0
    after = len(db.get_records(10000))
    rec("F5", f"并发写入 {n_threads} 线程×{per_thread} 条 + 并发异常注入",
        results["ok"] == n_threads * per_thread and results["locked"] == 0
        and (after - before) == n_threads * per_thread,
        f"ok={results['ok']}, locked={results['locked']}, 新增={after - before}, "
        f"耗时={conc_elapsed:.3f}s, errors={results['errors'][:3]}")

    # ---- F6: 残留句柄 ----
    handles, detail = lsof_db_handles()
    wal_left = [f for f in ("study.db-wal", "study.db-shm") if os.path.exists(db_path + f[8:])]
    rec("F6", "无残留 study.db 打开句柄", handles == 0,
        f"lsof 句柄数={handles}; 残留 WAL 文件={wal_left}")

    # ---- F7: integrity_check ----
    with db.connection() as conn:
        ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM practice_records").fetchone()[0]
        errs = conn.execute("SELECT COUNT(*) FROM error_bank").fetchone()[0]
    rec("F7", "PRAGMA integrity_check = ok", ic == "ok",
        f"integrity={ic}, practice_records={total}, error_bank={errs}, base={base_count}")

    passed = sum(1 for c in cases if c["ok"])
    print("=" * 60)
    print(f"K-02 故障注入：{passed}/{len(cases)} 通过")

    out = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "temp_db": db_path,
        "passed": passed, "total": len(cases),
        "cases": cases,
    }
    if result_path:
        os.makedirs(os.path.dirname(result_path), exist_ok=True)
        with open(result_path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print("结果已写入:", result_path)
    sys.exit(0 if passed == len(cases) else 1)


if __name__ == "__main__":
    main()