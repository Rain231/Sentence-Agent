# -*- coding: utf-8 -*-
"""
身份认证与权限控制模块
======================
单所有者账号登录。安全要点：
- 密码使用 PBKDF2-HMAC-SHA256 加盐哈希（标准库 hashlib），不存明文、不写进代码。
- 密码从环境变量读取：OWNER_PASSWORD_HASH（预先生成的哈希）或首次由用户本机生成。
- Session 使用随机会话 token，Cookie 设置 HttpOnly + SameSite=Lax（本地 http 时 Secure 可选）。
- 登录限流：防暴力破解（同 IP + 用户名失败计数 5 次锁定 5 分钟；另加同 IP 全局
  20 次失败锁定，防止换用户名绕过。IP 由 server.resolve_client_ip 决定，默认不信任
  客户端传入的 CF-Connecting-IP，见 K-11）。
- CSRF token：每个 session 绑定随机 token，POST 需携带。
- 会话固定防护：登录成功后重新生成 session id。

说明：Secure 标志在本地 http 环境下会导致浏览器不发送 cookie，因此
默认在本地开发关闭 Secure；公网部署（HTTPS，Cloudflare Tunnel）时通过
环境变量 FORCE_SECURE_COOKIE=1 开启。
"""

import os
import json
import hashlib
import secrets
import time
import threading

# ---------------------------------------------------------------------------
# 配置（全部来自环境变量，绝不写死密码）
# ---------------------------------------------------------------------------
# 所有者账号的用户名（默认 admin，可改）
OWNER_USERNAME = os.environ.get("OWNER_USERNAME", "admin")
# 所有者密码的 PBKDF2 哈希（格式：salt$hash_hex，用 generate_password_hash 生成）
# 若未设置，首次启动会提示如何生成；不会读取明文密码。
OWNER_PASSWORD_HASH = os.environ.get("OWNER_PASSWORD_HASH", "")
# 会话有效期（秒），默认 7 天
SESSION_TTL = int(os.environ.get("SESSION_TTL", str(7 * 24 * 3600)))
# 是否强制 Secure Cookie（公网 HTTPS 部署时设为 1）
FORCE_SECURE_COOKIE = os.environ.get("FORCE_SECURE_COOKIE", "0") == "1"

# PBKDF2 参数
_PBKDF2_ITERATIONS = 200_000
_SALT_BYTES = 16

# 登录限流：每 IP+用户名每窗口最多失败次数，超限锁定
_MAX_FAILURES = 5
# K-11：同一 IP 跨用户名（防止换用户名轮着猜）的每窗口总失败上限
_MAX_IP_FAILURES = 20
_FAIL_WINDOW = 300  # 5 分钟
_lock = threading.Lock()
_fail_records = {}     # {ip|username: [timestamps...]}
_ip_fail_records = {}  # {ip: [timestamps...]}  K-11 全局限流

# 会话存储：{session_id: {username, created, csrf_token}}
_sessions = {}
_sessions_lock = threading.Lock()


# ---------------------------------------------------------------------------
# 密码哈希
# ---------------------------------------------------------------------------
def generate_password_hash(password):
    """生成 PBKDF2 哈希，返回 'salt$hash_hex'。供用户本机生成后写入环境变量。"""
    salt = secrets.token_hex(_SALT_BYTES)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), _PBKDF2_ITERATIONS)
    return f"{salt}${dk.hex()}"


def verify_password(password, stored_hash):
    """校验密码。stored_hash 格式 'salt$hash_hex'。使用常量时间比较。"""
    try:
        salt, expected = stored_hash.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), _PBKDF2_ITERATIONS)
    return secrets.compare_digest(dk.hex(), expected)


# ---------------------------------------------------------------------------
# 登录限流（防暴力破解）
# ---------------------------------------------------------------------------
def _rate_key(ip, username):
    return f"{ip}|{username}"


def _prune(recs, now):
    return [t for t in recs if now - t < _FAIL_WINDOW]


def is_rate_limited(ip, username):
    """判断该 IP+用户名（或该 IP 全局）是否已被限流。"""
    with _lock:
        now = time.time()
        key = _rate_key(ip, username)
        recs = _prune(_fail_records.get(key, []), now)
        _fail_records[key] = recs
        ip_recs = _prune(_ip_fail_records.get(ip, []), now)
        _ip_fail_records[ip] = ip_recs
        return len(recs) >= _MAX_FAILURES or len(ip_recs) >= _MAX_IP_FAILURES


def is_ip_rate_limited(ip):
    """仅按 IP 的全局失败计数是否已超限（供测试/诊断）。"""
    with _lock:
        now = time.time()
        ip_recs = _prune(_ip_fail_records.get(ip, []), now)
        _ip_fail_records[ip] = ip_recs
        return len(ip_recs) >= _MAX_IP_FAILURES


def record_failure(ip, username):
    with _lock:
        now = time.time()
        key = _rate_key(ip, username)
        recs = _prune(_fail_records.get(key, []), now)
        recs.append(now)
        _fail_records[key] = recs
        ip_recs = _prune(_ip_fail_records.get(ip, []), now)
        ip_recs.append(now)
        _ip_fail_records[ip] = ip_recs


def clear_failures(ip, username):
    """登录成功：清掉该 IP+用户名 以及该 IP 的失败记录。"""
    with _lock:
        _fail_records.pop(_rate_key(ip, username), None)
        _ip_fail_records.pop(ip, None)


# ---------------------------------------------------------------------------
# Session 管理
# ---------------------------------------------------------------------------
def create_session(username):
    """登录成功后创建会话，返回 (session_id, csrf_token)。"""
    sid = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    with _sessions_lock:
        _sessions[sid] = {
            "username": username,
            "created": time.time(),
            "csrf_token": csrf,
        }
        # 清理过期会话
        now = time.time()
        expired = [k for k, v in _sessions.items() if now - v["created"] > SESSION_TTL]
        for k in expired:
            _sessions.pop(k, None)
    return sid, csrf


def get_session(sid):
    """根据 session id 获取会话，过期返回 None。"""
    if not sid:
        return None
    with _sessions_lock:
        s = _sessions.get(sid)
        if not s:
            return None
        if time.time() - s["created"] > SESSION_TTL:
            _sessions.pop(sid, None)
            return None
        return dict(s)


def destroy_session(sid):
    with _sessions_lock:
        _sessions.pop(sid, None)


def validate_csrf(sid, csrf):
    """校验 CSRF token。token 缺失、类型不对或会话无效一律返回 False。"""
    if not isinstance(csrf, str) or not csrf:
        return False
    s = get_session(sid)
    if not s:
        return False
    return secrets.compare_digest(s["csrf_token"], csrf)


def get_csrf_token(sid):
    """凭有效会话取回当前 CSRF token（供同源已登录页面重新获取令牌）。"""
    s = get_session(sid)
    if not s:
        return None
    return s["csrf_token"]


# ---------------------------------------------------------------------------
# Cookie 构造
# ---------------------------------------------------------------------------
def build_cookie_header(sid, max_age=SESSION_TTL):
    """构造 Set-Cookie 头。"""
    parts = [
        f"session={sid}",
        "HttpOnly",
        "Path=/",
        f"Max-Age={max_age}",
        "SameSite=Lax",
    ]
    if FORCE_SECURE_COOKIE:
        parts.append("Secure")
    return "; ".join(parts)


def build_logout_cookie_header():
    """构造清除会话 Cookie 的 Set-Cookie 头（退出登录时下发）。"""
    parts = [
        "session=",
        "HttpOnly",
        "Path=/",
        "Max-Age=0",
        "SameSite=Lax",
    ]
    if FORCE_SECURE_COOKIE:
        parts.append("Secure")
    return "; ".join(parts)


def cookie_value(sid):
    return f"session={sid}; HttpOnly; Path=/; Max-Age={SESSION_TTL}; SameSite=Lax"


# ---------------------------------------------------------------------------
# 登录尝试（供 server 调用）
# ---------------------------------------------------------------------------
def try_login(username, password, ip):
    """尝试登录。返回 (ok, sid, csrf, error_msg)。"""
    # 1. 限流检查
    if is_rate_limited(ip, username):
        return (False, None, None, "尝试次数过多，请 5 分钟后再试")

    # 2. 未配置密码哈希时，拒绝登录（提示用户先本机生成）
    if not OWNER_PASSWORD_HASH:
        return (False, None, None, "服务端未配置密码，请联系管理员")

    # 3. 校验用户名和密码
    if username != OWNER_USERNAME or not verify_password(password, OWNER_PASSWORD_HASH):
        record_failure(ip, username)
        return (False, None, None, "用户名或密码错误")

    # 4. 成功：清理失败记录，创建会话（防会话固定：全新 sid）
    clear_failures(ip, username)
    sid, csrf = create_session(username)
    return (True, sid, csrf, "")


def is_configured():
    """是否已配置密码（供 server 启动提示）。"""
    return bool(OWNER_PASSWORD_HASH)


if __name__ == "__main__":
    # 本机生成密码哈希的命令行工具（不涉及真实密码）
    import sys
    if len(sys.argv) == 2:
        h = generate_password_hash(sys.argv[1])
        print("请将以下内容设置为环境变量 OWNER_PASSWORD_HASH：")
        print(f"export OWNER_PASSWORD_HASH='{h}'")
    else:
        print("用法：python3 auth.py <密码>   （生成密码哈希，不保存明文）")
        print("提示：为安全起见，建议在终端手动生成后，只把哈希写入环境变量。")
