# -*- coding: utf-8 -*-
"""
造句训练 Agent 主服务
=====================
使用 Python 标准库 http.server 实现（零第三方依赖），
提供 JSON API 供前端网页调用。

接口：
  GET  /api/health              — 健康检查
  GET  /api/kb_stats            — 知识库统计
  GET  /api/question?mode=xxx   — 获取一道题（mode: sentence/word/translation/grammar/review）
  POST /api/submit              — 提交答案，返回评分
  GET  /api/stats               — 学习统计
  GET  /api/errors              — 错题列表
  POST /api/ignore_error        — 标记错题为“不用学”，以后不再抽取
  GET  /api/auth/csrf           — 凭有效会话取回 CSRF token（V1.0.1 K-01）
  POST /api/auth/logout         — 退出登录（需登录 + CSRF，并清除 Cookie）
  GET  /                        — 公开首页

V1.0.1 修复要点：
- K-01：新增 GET /api/auth/csrf；退出登录改为 POST + CSRF + 清 Cookie；CSRF 校验更健壮
- K-03/K-04：未登录访问私人页面 302 跳转 /login?next=...；API 仍返回 401 JSON
- K-10：JSON 解析失败 / 字段类型或范围非法 → 400 并给出明确中文提示；500 不再泄露内部异常

V1.1 安全收尾：
- K-11：不再无条件信任 CF-Connecting-IP；仅当 TRUST_PROXY=1 且直连对端是可信代理
  （默认本机回环，cloudflared 与站点同机）时才采用该头，否则用真实对端 IP 限流
- K-12：所有响应统一加 CSP / X-Content-Type-Options / X-Frame-Options / Referrer-Policy /
  Permissions-Policy 等安全响应头（HTTPS 部署时再加 HSTS）
"""

import ipaddress
import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

from knowledge_base import KnowledgeBase
import database as db
from selector import TopicSelector
from ai_client import get_scorer
import dialogue_service as ds
import coach_service as cs
import listening_service as ls
import voice_service
import auth

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

MAX_BODY_BYTES = 1024 * 1024  # 1 MB
SUBMIT_MODES = {"sentence", "word", "translation", "grammar", "review"}

# ---------------------------------------------------------------------------
# K-11：客户端 IP 解析（限流用）
# ---------------------------------------------------------------------------
# 默认不信任任何代理头：CF-Connecting-IP 是普通请求头，客户端可随意伪造。
# 只有明确部署在可信反向代理（如本机 cloudflared）后面时才设 TRUST_PROXY=1，
# 并且只有直连对端 peer_ip 属于 TRUSTED_PROXIES 时才采用 CF-Connecting-IP。
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0").strip() == "1"

# 安全响应头（K-12）
# 说明：script-src 仅允许同源脚本（页面无内联 <script>、无内联事件处理器）；
#       style-src 需要 'unsafe-inline'，因为页面模板里有 style="…" 的内联样式；
#       media-src 允许 data: / blob:，用于播放 TTS 返回的 base64 音频（data:audio/wav）。
CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "media-src 'self' data: blob:; "
    "connect-src 'self'; "
    "font-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


def _normalize_ip(value):
    """把 IP 文本规范化成字符串；非法（含空、带空格的多值、超长）返回 None。"""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or len(raw) > 64 or "," in raw or " " in raw:
        return None
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return str(ip)


def _load_trusted_proxies():
    raw = os.environ.get("TRUSTED_PROXIES", "127.0.0.1,::1")
    out = set()
    for part in raw.split(","):
        ip = _normalize_ip(part)
        if ip:
            out.add(ip)
    return out


TRUSTED_PROXIES = _load_trusted_proxies()


def resolve_client_ip(peer_ip, cf_header=None, trust_proxy=None, trusted_proxies=None):
    """决定限流使用的客户端 IP（纯函数，便于单测）。

    - 默认不信任 CF-Connecting-IP；
    - 仅当 trust_proxy 为真、直连对端 peer_ip 在 trusted_proxies 内、且该头是
      单个合法 IP 时，才采用 CF-Connecting-IP；否则一律用直连对端地址。
    - 不读取 X-Forwarded-For 等其他可由客户端伪造的头。
    """
    if trust_proxy is None:
        trust_proxy = TRUST_PROXY
    if trusted_proxies is None:
        trusted_proxies = TRUSTED_PROXIES
    peer = _normalize_ip(peer_ip) or "unknown"
    if trust_proxy and peer in trusted_proxies and cf_header:
        cand = _normalize_ip(cf_header)
        if cand:
            return cand
    return peer

kb = KnowledgeBase()
scorer = get_scorer()
selector = TopicSelector(kb, db)


class ApiError(Exception):
    """带 HTTP 状态码的业务/参数错误，统一转成 {"error": message}。"""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# ---------------------------------------------------------------------------
# 参数校验工具
# ---------------------------------------------------------------------------
def _require_dict(payload):
    if not isinstance(payload, dict):
        raise ApiError("请求体必须是 JSON 对象")
    return payload


def _get_str(payload, key, default="", max_len=2000, required=False):
    val = payload.get(key, default)
    if val is None:
        val = default
    if not isinstance(val, str):
        raise ApiError(f"字段 {key} 必须是字符串")
    if len(val) > max_len:
        raise ApiError(f"字段 {key} 过长（最多 {max_len} 个字符）")
    if required and not val.strip():
        raise ApiError(f"字段 {key} 不能为空")
    return val


def _to_int(value, field, minimum=None, maximum=None):
    """把 int 或纯数字字符串转成整数；非法时抛 400。"""
    if isinstance(value, bool) or value is None:
        raise ApiError(f"{field} 必须是整数")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        n = int(value.strip())
    else:
        raise ApiError(f"{field} 必须是整数")
    if minimum is not None and n < minimum:
        raise ApiError(f"{field} 不能小于 {minimum}")
    if maximum is not None and n > maximum:
        raise ApiError(f"{field} 不能大于 {maximum}")
    return n


# ---------------------------------------------------------------------------
# 业务处理
# ---------------------------------------------------------------------------
def handle_submit(payload):
    """处理答案提交，返回评分 + 记录。字段非法时抛 ApiError（→ 400）。"""
    _require_dict(payload)

    mode = payload.get("mode", "sentence")
    if not isinstance(mode, str) or mode not in SUBMIT_MODES:
        raise ApiError("mode 参数不合法（可选：sentence / word / translation / grammar）")
    if mode == "review":
        mode = "sentence"

    question = _get_str(payload, "question", max_len=1000).strip()
    reference = _get_str(payload, "reference", max_len=2000)
    user_answer = _get_str(payload, "answer", max_len=2000).strip()
    word = _get_str(payload, "word", max_len=100)
    chapter = _get_str(payload, "chapter", max_len=200)
    raw_item_id = payload.get("sentence_id") or payload.get("item_key") or ""
    item_id = _get_str({"item_id": raw_item_id}, "item_id", max_len=80) if raw_item_id else ""
    if not item_id and reference:
        for s in kb.sentences:
            if (s.get("english") or "").strip() == reference.strip():
                item_id = s.get("id", "")
                break
    hint_used = payload.get("hint_used", False)
    if not isinstance(hint_used, bool):
        raise ApiError("hint_used 必须是布尔值（true/false）")

    independent = payload.get("independent", True)
    if not isinstance(independent, bool):
        raise ApiError("independent 必须是布尔值（true/false）")

    if not question:
        raise ApiError("题目内容不能为空（question）")
    if not user_answer:
        raise ApiError("请先输入你的英文回答")

    result = scorer.evaluate(
        user_answer, reference, topic_type=mode,
        word=word or None, ref_zh=question, chapter=chapter,
    )

    # 掌握程度判定
    if result.correct:
        mastery = "已掌握"
    elif result.error_types:
        mastery = "未掌握"
    else:
        mastery = "部分掌握"

    # 记录到数据库（连接异常/回滚由 database.connection() 保证）
    record_id = db.add_record(
        mode=mode,
        question=question,
        reference=reference,
        user_answer=user_answer,
        correct_answer=result.correct_answer,
        is_correct=result.correct,
        error_types=result.error_types,
        error_reason=result.explanation,
        independent=independent,
        mastery=mastery,
        detail={"similar_sentence": result.similar_sentence},
        item_id=item_id or None,
        hint_used=hint_used,
    )

    return {
        "record_id": record_id,
        "correct": result.correct,
        "correct_answer": result.correct_answer,
        "errors": result.errors,
        "explanation": result.explanation,
        "similar_sentence": result.similar_sentence,
        "error_types": result.error_types,
        "mastery": mastery,
    }


def handle_question(mode):
    """获取一道题。review 模式从错题库出题。"""
    if mode == "review":
        errs = db.get_error_bank_unique(limit=100)
        if not errs:
            return {"error": "暂无错题，先去练习吧！"}
        import random
        e = random.choice(errs)
        sentence_id = _sentence_id_for_reference(
            e.get("reference") or e.get("correct_answer") or ""
        )
        return {
            "mode": "review",
            "question": e["question"],
            "reference": e["reference"],
            "user_answer": e["user_answer"],
            "correct_answer": e["correct_answer"],
            "error_reason": e["error_reason"],
            "error_id": e["id"],
            "sentence_id": sentence_id,
        }
    return selector.select(mode)


def _sentence_id_for_reference(reference):
    target = " ".join((reference or "").strip().lower().split())
    if not target:
        return ""
    for sentence in kb.sentences:
        current = " ".join((sentence.get("english") or "").strip().lower().split())
        if current == target:
            return sentence.get("id", "")
    return ""


def handle_public_progress():
    """公开成长数据（脱敏）：只返回统计数字，不暴露任何原始题目/单词/对话。"""
    stats = db.get_stats()
    d_stats = db.get_dialogue_stats()
    return {
        "learning_days": _count_learning_days(),
        "total_vocabulary": kb.stats()["vocabulary"],       # 知识库收录的单词总数（公开知识）
        "total_practice": stats["total"],                    # 总练习次数
        "sentence_accuracy": stats["accuracy"],              # 造句正确率（百分比）
        "dialogue_sessions": d_stats["total_sessions"],      # 口语对话次数
        # 脱敏：不返回具体题目、单词列表、错题详情、对话原文
    }


def _count_learning_days():
    """统计有学习记录的不同日期数（学习天数）。"""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT date(date) d FROM practice_records UNION "
            "SELECT DISTINCT date(date) d FROM dialogue_sessions"
        ).fetchall()
    return len(rows)


# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    # 公开页面（无需登录）
    PUBLIC_PAGES = {"/", "/index.html", "/about", "/features", "/method", "/progress", "/login"}
    # 公开 API（健康检查 + 登录 + 登录状态 + 脱敏成长数据）
    PUBLIC_APIS = {"/api/health", "/api/auth/login", "/api/auth/status",
                   "/api/public/progress"}
    # 私人页面（需登录）
    PRIVATE_PAGES = {"/app", "/dialogue", "/coach", "/listening"}
    PRIVATE_PAGE_FILES = {
        "/app": "index.html",
        "/dialogue": "dialogue.html",
        "/coach": "coach.html",
        "/listening": "listening.html",
    }

    def _get_client_ip(self):
        # K-11：仅可信代理后面才采用 CF-Connecting-IP；默认用直连对端地址（客户端无法伪造）
        peer = self.client_address[0] if self.client_address else ""
        return resolve_client_ip(peer, self.headers.get("CF-Connecting-IP"))

    # ------------------------------------------------------------------
    # K-12：统一安全响应头（所有响应都带，包括 JSON / 静态文件 / 302 / 401 / 404 / 500）
    # ------------------------------------------------------------------
    def _security_headers(self):
        headers = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": CSP_POLICY,
            "Permissions-Policy": "camera=(), microphone=(self), geolocation=(), payment=(), usb=()",
            "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "same-origin",
        }
        if auth.FORCE_SECURE_COOKIE:
            # 仅 HTTPS 部署（FORCE_SECURE_COOKIE=1）时下发 HSTS；本地 http 不下发
            headers["Strict-Transport-Security"] = "max-age=31536000"
        return headers

    def end_headers(self):
        for k, v in self._security_headers().items():
            self.send_header(k, v)
        super().end_headers()

    def _get_cookies(self):
        """解析请求 Cookie 头，返回 dict。"""
        cookies = {}
        header = self.headers.get("Cookie", "")
        for part in header.split(";"):
            if "=" in part:
                k, _, v = part.strip().partition("=")
                cookies[k.strip()] = v.strip()
        return cookies

    def _get_session_id(self):
        return self._get_cookies().get("session", "")

    def _is_authenticated(self):
        sid = self._get_session_id()
        return auth.get_session(sid) is not None

    def _require_auth(self):
        """API 鉴权：未登录返回 401 JSON，已登录返回 True。"""
        if self._is_authenticated():
            return True
        self._send_json({
            "error": "unauthorized",
            "message": "未登录或登录已过期，请重新登录",
            "redirect": "/login",
        }, 401)
        return False

    def _require_page_auth(self, path):
        """页面鉴权：未登录/登录已过期 → 302 跳转登录页并带上返回地址（K-04）。"""
        sid = self._get_session_id()
        if auth.get_session(sid) is not None:
            return True
        query = "next=" + quote(path, safe="")
        if sid:
            query += "&expired=1"   # 带着旧 Cookie 但会话已失效：提示"登录已过期"
        self._redirect("/login?" + query)
        return False

    def _check_csrf(self, payload):
        """校验 CSRF token：优先请求头 X-CSRF-Token，其次 JSON 体 csrf_token。"""
        sid = self._get_session_id()
        token = self.headers.get("X-CSRF-Token", "")
        if not token and isinstance(payload, dict):
            token = payload.get("csrf_token", "")
        return auth.validate_csrf(sid, token)

    def _send_json(self, obj, status=200, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location, status=302):
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_file(self, path, ctype):
        # 防路径遍历：确保解析后的真实路径仍在 STATIC_DIR 内
        real_static = os.path.realpath(STATIC_DIR)
        real_path = os.path.realpath(path)
        if not real_path.startswith(real_static + os.sep) and real_path != real_static:
            self._send_json({"error": "forbidden"}, 403)
            return
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            self._send_json({"error": "not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_audio(self, path, ctype="audio/wav"):
        """发送听力音频（只允许 audio/listening 目录下的 wav，防路径遍历）。"""
        base = os.path.realpath(voice_service.listening_audio_dir())
        real_path = os.path.realpath(path)
        if os.path.dirname(real_path) != base or not real_path.endswith(".wav"):
            self._send_json({"error": "forbidden"}, 403)
            return
        try:
            with open(real_path, "rb") as f:
                body = f.read()
        except OSError:
            self._send_json({"error": "音频文件不存在，请重新播放"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        try:
            self._route_get(parsed.path, parse_qs(parsed.query))
        except ApiError as e:
            self._safe_send_json({"error": e.message}, e.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            self._safe_send_json({"error": "服务器内部错误，请稍后重试"}, 500)

    def _route_get(self, path, qs):
        # ---------- 登录页（公开） ----------
        if path == "/login":
            self._send_file(os.path.join(STATIC_DIR, "login.html"), "text/html; charset=utf-8")
            return

        # ---------- 公开首页 ----------
        if path == "/" or path == "/index.html":
            self._send_file(os.path.join(STATIC_DIR, "public_home.html"), "text/html; charset=utf-8")
            return

        # ---------- 其他公开页面 ----------
        if path == "/about":
            self._send_file(os.path.join(STATIC_DIR, "public_about.html"), "text/html; charset=utf-8")
            return
        if path == "/features":
            self._send_file(os.path.join(STATIC_DIR, "public_features.html"), "text/html; charset=utf-8")
            return
        if path == "/method":
            self._send_file(os.path.join(STATIC_DIR, "public_method.html"), "text/html; charset=utf-8")
            return
        if path == "/progress":
            self._send_file(os.path.join(STATIC_DIR, "public_progress.html"), "text/html; charset=utf-8")
            return

        # ---------- 静态资源 ----------
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            fpath = os.path.join(STATIC_DIR, rel)
            if rel.endswith(".css"):
                self._send_file(fpath, "text/css; charset=utf-8")
            elif rel.endswith(".js"):
                self._send_file(fpath, "application/javascript; charset=utf-8")
            else:
                self._send_file(fpath, "text/plain")
            return

        # ---------- 公开 API（无需鉴权） ----------
        if path == "/api/health":
            self._send_json({"status": "ok", "kb": kb.stats()})
            return
        if path == "/api/auth/status":
            sid = self._get_session_id()
            s = auth.get_session(sid)
            self._send_json({"authenticated": s is not None,
                             "username": s["username"] if s else None,
                             "configured": auth.is_configured()})
            return
        if path == "/api/public/progress":
            self._send_json(handle_public_progress())
            return
        if path == "/api/auth/logout":
            self._send_json({"error": "请使用 POST 方式退出登录"}, 405)
            return

        # ---------- 私人页面（需登录；未登录 302 到登录页） ----------
        if path in self.PRIVATE_PAGES:
            if not self._require_page_auth(path):
                return
            fname = self.PRIVATE_PAGE_FILES[path]
            self._send_file(os.path.join(STATIC_DIR, fname), "text/html; charset=utf-8")
            return

        # ---------- 私人 API（需鉴权，未登录 401 JSON） ----------
        if path.startswith("/api/"):
            if not self._require_auth():
                return

            # K-01：同源已登录页面可凭 Cookie 取回当前会话的 CSRF token
            if path == "/api/auth/csrf":
                s = auth.get_session(self._get_session_id())
                if not s:
                    self._require_auth()
                    return
                self._send_json({"csrf_token": s["csrf_token"]})
                return
            if path == "/api/kb_stats":
                self._send_json(kb.stats())
                return
            if path == "/api/question":
                mode = qs.get("mode", ["sentence"])[0]
                self._send_json(handle_question(mode))
                return
            if path == "/api/stats":
                self._send_json(db.get_stats())
                return
            if path == "/api/errors":
                items = db.get_error_bank_unique(200)
                for item in items:
                    item["sentence_id"] = _sentence_id_for_reference(
                        item.get("reference") or item.get("correct_answer") or ""
                    )
                self._send_json({"items": items})
                return
            # ---------- 口语陪练 ----------
            if path == "/api/dialogue/scenes":
                self._send_json({"scenes": ds.get_scenes()})
                return
            if path == "/api/dialogue/asr_status":
                self._send_json(ds.asr_status())
                return
            if path == "/api/dialogue/api_usage":
                self._send_json(ds.get_api_usage())
                return
            if path == "/api/dialogue/weak_points":
                self._send_json({"items": db.get_weak_points()})
                return
            if path == "/api/dialogue/sessions":
                self._send_json({"items": db.list_sessions()})
                return
            # ---------- Learning Coach ----------
            if path == "/api/coach/summary":
                self._send_json(cs.summary_view())
                return
            if path == "/api/coach/abilities":
                self._send_json(cs.abilities_view())
                return
            if path == "/api/coach/plan":
                raw = qs.get("minutes", [None])[0]
                if raw is None or raw == "":
                    self._send_json(cs.plan_view(None))
                    return
                try:
                    m = int(raw)
                except (TypeError, ValueError):
                    raise ApiError("minutes 必须是 5–240 之间的整数")
                if m < 5 or m > 240:
                    raise ApiError("minutes 必须在 5–240 之间")
                self._send_json(cs.plan_view(m))
                return
            if path == "/api/coach/review":
                self._send_json(cs.review_view())
                return
            if path == "/api/coach/weekly":
                self._send_json(cs.weekly_view())
                return
            if path == "/api/coach/export":
                self._send_json({"report": cs.export_report()})
                return

            # ---------- Listening Agent V1.0（听力听写；仅打字，不接入 ASR） ----------
            if path == "/api/listening/quiz":
                focus = (qs.get("focus", ["all"])[0] or "all").strip()
                raw_count = qs.get("count", [str(ls.QUIZ_SIZE)])[0]
                try:
                    c = int(raw_count)
                except (TypeError, ValueError):
                    raise ApiError("count 必须是 1 到 10 之间的整数")
                try:
                    self._send_json(ls.build_quiz(focus, c))
                except ValueError as e:
                    raise ApiError(str(e))
                return
            if path == "/api/listening/audio":
                qid = (qs.get("qid", [""])[0] or "").strip()
                rate = (qs.get("rate", ["normal"])[0] or "normal").strip()
                if not qid:
                    raise ApiError("缺少 qid 参数（听力题目编号）")
                if len(qid) > 32:
                    raise ApiError("qid 参数过长")
                if rate not in ls.RATE_WPM:
                    raise ApiError("rate 参数不合法（可选：normal / slow）")
                try:
                    apath, err = ls.get_audio(qid, rate)
                except LookupError as e:
                    raise ApiError(str(e), 404)
                except ValueError as e:
                    raise ApiError(str(e))
                if not apath:
                    print("[listening] audio failed:", err)
                    raise ApiError("听力音频生成失败，请确认本机 say 与 afconvert 可用", 500)
                self._send_audio(apath)
                return
            if path == "/api/listening/history":
                raw_limit = qs.get("limit", ["20"])[0]
                try:
                    limit = int(raw_limit)
                except (TypeError, ValueError):
                    raise ApiError("limit 必须是 1 到 100 之间的整数")
                try:
                    self._send_json(ls.history_view(limit))
                except ValueError as e:
                    raise ApiError(str(e))
                return
            if path == "/api/listening/mistakes":
                raw_limit = qs.get("limit", ["50"])[0]
                try:
                    limit = int(raw_limit)
                except (TypeError, ValueError):
                    raise ApiError("limit 必须是 1 到 200 之间的整数")
                try:
                    self._send_json(ls.mistakes_view(limit))
                except ValueError as e:
                    raise ApiError(str(e))
                return
            self._send_json({"error": "not found"}, 404)
            return

        self._send_json({"error": "not found"}, 404)

    # ------------------------------------------------------------------
    # POST
    # ------------------------------------------------------------------
    def _read_json_body(self):
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            raise ApiError("请求头 Content-Length 不合法")
        if length < 0:
            raise ApiError("请求长度不合法")
        if length > MAX_BODY_BYTES:
            raise ApiError("请求体过大", 413)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ApiError("请求体必须是 UTF-8 编码的 JSON")
        if not text.strip():
            return {}
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            raise ApiError("请求格式错误：请求体不是合法的 JSON")

    def _safe_send_json(self, obj, status):
        try:
            self._send_json(obj, status)
        except Exception:
            pass

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            payload = self._read_json_body()
        except ApiError as e:
            self._send_json({"error": e.message}, e.status)
            return
        try:
            self._route_post(path, payload)
        except ApiError as e:
            self._send_json({"error": e.message}, e.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()   # 堆栈只写服务端日志，不回传给客户端
            self._safe_send_json({"error": "服务器内部错误，请稍后重试"}, 500)

    def _route_post(self, path, payload):
        # ---------- 登录（公开，无需 CSRF，但有防暴力破解限流） ----------
        if path == "/api/auth/login":
            _require_dict(payload)
            username = payload.get("username", "")
            password = payload.get("password", "")
            if not isinstance(username, str) or not isinstance(password, str):
                self._send_json({"ok": False, "error": "用户名和密码必须是字符串"}, 400)
                return
            ip = self._get_client_ip()
            ok, sid, csrf, err = auth.try_login(username, password, ip)
            if not ok:
                self._send_json({"ok": False, "error": err}, 401)
                return
            body = json.dumps({"ok": True, "csrf_token": csrf}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Set-Cookie", auth.build_cookie_header(sid))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        # ---------- 退出登录（需登录 + CSRF，且清除 Cookie） ----------
        if path == "/api/auth/logout":
            if not self._require_auth():
                return
            if not self._check_csrf(payload):
                self._send_json({"error": "安全校验失败（CSRF 令牌无效或已过期），请刷新页面后重试"}, 403)
                return
            auth.destroy_session(self._get_session_id())
            self._send_json({"ok": True},
                            extra_headers={"Set-Cookie": auth.build_logout_cookie_header()})
            return

        # ---------- 鉴权 + CSRF：所有其他 POST API ----------
        if path.startswith("/api/"):
            if not self._require_auth():
                return
            if not self._check_csrf(payload):
                self._send_json({"error": "安全校验失败（CSRF 令牌无效或已过期），请刷新页面后重试"}, 403)
                return
        else:
            self._send_json({"error": "not found"}, 404)
            return

        if path == "/api/submit":
            self._send_json(handle_submit(payload))
            return

        if path == "/api/mark_reviewed":
            _require_dict(payload)
            eid = _to_int(payload.get("error_id"), "error_id", minimum=1)
            if not db.mark_reviewed(eid):
                raise ApiError("错题不存在或已被删除", 404)
            self._send_json({"ok": True})
            return

        if path == "/api/ignore_error":
            _require_dict(payload)
            eid = _to_int(payload.get("error_id"), "error_id", minimum=1)
            item_id = payload.get("item_id", "")
            if not isinstance(item_id, str) or len(item_id) > 128:
                raise ApiError("item_id 必须是长度不超过 128 的字符串")
            if not db.ignore_error(eid, item_id=item_id.strip() or None):
                raise ApiError("错题不存在或已被删除", 404)
            self._send_json({"ok": True, "ignored": True})
            return

        # ---------- 口语陪练 ----------
        if path == "/api/dialogue/start":
            _require_dict(payload)
            scene = payload.get("scene", "Greeting")
            if not isinstance(scene, str) or scene not in ds.SCENES:
                raise ApiError("未知场景，请选择有效场景")
            level = _to_int(payload.get("level", 1), "level", minimum=1, maximum=5)
            self._send_json(ds.start_dialogue(scene, level))
            return

        if path == "/api/dialogue/message":
            _require_dict(payload)
            session_id = _to_int(payload.get("session_id"), "session_id", minimum=1)
            text = payload.get("text", "")
            if not isinstance(text, str) or not text.strip():
                raise ApiError("请输入内容后再发送")
            if len(text) > 2000:
                raise ApiError("输入内容过长（最多 2000 个字符）")
            signals = payload.get("signals", {})
            if signals is None:
                signals = {}
            if not isinstance(signals, dict):
                raise ApiError("signals 必须是对象")
            result = ds.send_message(session_id, text, signals)
            if "error" in result:
                self._send_json(result, 404 if "不存在" in result["error"] else 400)
                return
            self._send_json(result)
            return

        if path == "/api/dialogue/end":
            _require_dict(payload)
            session_id = _to_int(payload.get("session_id"), "session_id", minimum=1)
            result = ds.end_dialogue(session_id)
            if "error" in result:
                self._send_json(result, 404)
                return
            self._send_json(result)
            return

        if path == "/api/dialogue/tts":
            _require_dict(payload)
            text = payload.get("text", "")
            if not isinstance(text, str) or not text.strip():
                raise ApiError("文本不能为空")
            if len(text) > 500:
                raise ApiError("文本过长（最多 500 个字符）")
            rate = _to_int(payload.get("rate", 170), "rate", minimum=80, maximum=300)
            self._send_json(ds.synth(text, rate))
            return

        # ---------- Learning Coach ----------
        if path == "/api/coach/advice":
            _require_dict(payload)
            question = payload.get("question", "")
            if not isinstance(question, str):
                raise ApiError("question 必须是字符串")
            if len(question) > 2000:
                raise ApiError("问题过长（最多 2000 个字符）")
            self._send_json({"answer": cs.advisor_answer(question)})
            return

        # ---------- Listening Agent V1.0 ----------
        if path == "/api/listening/submit":
            _require_dict(payload)
            qid = _get_str(payload, "question_id", max_len=32, required=True).strip()
            answer = _get_str(payload, "answer", max_len=1000)
            rate = _get_str(payload, "rate", "normal", max_len=10)
            if rate not in ls.SUBMIT_RATES:
                raise ApiError("rate 参数不合法（可选：normal / slow / mixed）")
            plays = _to_int(payload.get("plays", 0), "plays", minimum=0, maximum=999)
            try:
                result = ls.submit_answer(qid, answer, rate, plays)
            except ValueError as e:
                raise ApiError(str(e))
            except LookupError as e:
                raise ApiError(str(e), 404)
            self._send_json(result)
            return

        if path == "/api/listening/review":
            _require_dict(payload)
            mid = _to_int(payload.get("mistake_id"), "mistake_id", minimum=1)
            try:
                result = ls.mark_reviewed(mid)
            except ValueError as e:
                raise ApiError(str(e))
            except LookupError as e:
                raise ApiError(str(e), 404)
            self._send_json(result)
            return

        self._send_json({"error": "not found"}, 404)

    def log_message(self, fmt, *args):
        pass  # 静默访问日志；异常堆栈由 traceback 输出到终端


def run(port=8000):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"✅ 英语学习 Agent 已启动：http://127.0.0.1:{port}")
    print(f"   知识库统计：{kb.stats()}")
    print(f"   AI 对话：{'DeepSeek 已配置' if ds.ai.enabled else '未配置 DEEPSEEK_API_KEY，使用本地模板'}")
    print(f"   语音合成：{'macOS say 可用' if ds.tts.available() else '不可用'}")
    if auth.is_configured():
        print(f"   身份认证：已启用（所有者账号 {auth.OWNER_USERNAME}，单用户模式）")
    else:
        print("   ⚠️ 身份认证：未配置密码！请先本机运行：")
        print("      python3 auth.py <你的密码>  得到哈希后设置环境变量 OWNER_PASSWORD_HASH")
    print("   按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
        server.server_close()


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    run(port)
