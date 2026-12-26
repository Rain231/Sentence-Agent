# -*- coding: utf-8 -*-
"""
数据备份脚本
============
备份 study.db（学习记录）和 English_Agent/data/*.json（知识库）到备份目录，
保留最近 N 份（默认 30），支持查看和恢复。

用法：
  python3 backup.py            # 执行一次备份
  python3 backup.py --list     # 列出所有备份
  python3 backup.py --restore <备份目录名>   # 恢复到指定备份
"""

import os
import sys
import json
import shutil
import argparse
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)  # 英语口语学习/
BACKUP_DIR = os.path.join(PROJECT_DIR, "backups")
DB_PATH = os.path.join(BASE_DIR, "study.db")
KB_DATA_DIR = os.path.join(PROJECT_DIR, "English_Agent", "data")

KEEP = 30  # 保留最近 30 份


def do_backup():
    """执行一次备份，返回备份目录名。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(BACKUP_DIR, ts)
    os.makedirs(dest, exist_ok=True)

    # 备份数据库
    if os.path.exists(DB_PATH):
        shutil.copy2(DB_PATH, os.path.join(dest, "study.db"))

    # 备份知识库 JSON
    if os.path.isdir(KB_DATA_DIR):
        kb_dest = os.path.join(dest, "data")
        shutil.copytree(KB_DATA_DIR, kb_dest)

    # 写入备份元信息
    meta = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "db": os.path.exists(DB_PATH),
        "kb": os.path.isdir(KB_DATA_DIR),
    }
    with open(os.path.join(dest, "backup_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    # 清理旧备份
    _prune()
    return ts


def _prune():
    """保留最近 KEEP 份，删除更早的。"""
    dirs = sorted([d for d in os.listdir(BACKUP_DIR)
                   if os.path.isdir(os.path.join(BACKUP_DIR, d))], reverse=True)
    for old in dirs[KEEP:]:
        shutil.rmtree(os.path.join(BACKUP_DIR, old), ignore_errors=True)


def list_backups():
    dirs = sorted([d for d in os.listdir(BACKUP_DIR)
                   if os.path.isdir(os.path.join(BACKUP_DIR, d))], reverse=True)
    if not dirs:
        print("暂无备份。")
        return
    print(f"共 {len(dirs)} 份备份（保留最近 {KEEP} 份）：")
    for d in dirs:
        meta_path = os.path.join(BACKUP_DIR, d, "backup_meta.json")
        info = ""
        if os.path.exists(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                m = json.load(f)
            info = f"  db={m.get('db')}  kb={m.get('kb')}"
        print(f"  {d}{info}")


def restore(name):
    """从指定备份恢复。"""
    src = os.path.join(BACKUP_DIR, name)
    if not os.path.isdir(src):
        print(f"备份 {name} 不存在。")
        return

    # 恢复数据库
    src_db = os.path.join(src, "study.db")
    if os.path.exists(src_db):
        shutil.copy2(src_db, DB_PATH)
        print(f"已恢复数据库 → {DB_PATH}")

    # 恢复知识库
    src_kb = os.path.join(src, "data")
    if os.path.isdir(src_kb):
        if os.path.isdir(KB_DATA_DIR):
            shutil.rmtree(KB_DATA_DIR)
        shutil.copytree(src_kb, KB_DATA_DIR)
        print(f"已恢复知识库 → {KB_DATA_DIR}")

    print(f"恢复完成（来自备份 {name}）。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="数据备份工具")
    parser.add_argument("--list", action="store_true", help="列出所有备份")
    parser.add_argument("--restore", metavar="备份目录名", help="恢复指定备份")
    args = parser.parse_args()

    os.makedirs(BACKUP_DIR, exist_ok=True)

    if args.list:
        list_backups()
    elif args.restore:
        restore(args.restore)
    else:
        ts = do_backup()
        print(f"备份完成 → {os.path.join(BACKUP_DIR, ts)}")
