# -*- coding: utf-8 -*-
"""
语音服务封装
============
- 语音合成（TTS）：优先使用 macOS 自带 `say` 命令（免费离线，支持语速/音色/导出音频）。
- 语音识别（ASR）：预留接口，当前未接入真识别，后续可在此接入本地 Whisper 等，
  只需实现 recognize(audio_bytes) -> text。

V1.1 K-14：TTS 临时文件安全清理
--------------------------------
- 中间文件（tts_xxx.aiff / tts_xxx.wav）只在合成请求处理期间使用：
  `synthesize_to_base64()` 读完音频后立即删除，不在 audio/ 留下垃圾。
- 兜底清理 `cleanup_audio(max_age_hours)`：
    * 只处理 audio/ 目录下、文件名以 `tts_` 开头、扩展名为 .aiff/.wav 的普通文件；
    * 不跟随符号链接，realpath 必须仍在 audio/ 目录内；
    * **跳过正在使用的文件**（`_active_files` 中登记的、正在生成或读取的文件）；
    * **跳过修改时间在保留期内的新文件**（默认 24 小时，可用 TTS_KEEP_HOURS 配置）；
    * 单个文件删除失败不影响其他文件；
    * 每次合成前最多每 10 分钟自动清理一次（TTS_CLEANUP_INTERVAL 秒）。
- 手动清理：`python3 voice_service.py --cleanup [保留小时数]`
"""

import os
import subprocess
import base64
import hashlib
import json
import threading
import time
import uuid

AUDIO_DIR = os.environ.get("TTS_AUDIO_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "audio")
TTS_KEEP_HOURS = float(os.environ.get("TTS_KEEP_HOURS", "24"))
TTS_CLEANUP_INTERVAL = float(os.environ.get("TTS_CLEANUP_INTERVAL", "600"))

_FILE_PREFIX = "tts_"
_ALLOWED_EXTS = (".aiff", ".wav")

_audio_lock = threading.Lock()
_active_files = set()      # 正在生成 / 读取的临时音频 realpath 集合（清理时跳过）
_last_cleanup = 0.0

# 听力训练音频缓存（audio/listening/，内容寻址，可重建）
LISTENING_KEEP_HOURS = float(os.environ.get("LISTENING_KEEP_HOURS", str(7 * 24)))
LISTENING_MAX_MB = float(os.environ.get("LISTENING_MAX_MB", "50"))
_LISTENING_PREFIX = "listen_"
_listening_gen_lock = threading.Lock()


def _audio_dir():
    """返回当前音频目录（读模块变量，便于测试时指向临时目录）。"""
    d = AUDIO_DIR
    os.makedirs(d, exist_ok=True)
    return d


def _mark_active(path):
    with _audio_lock:
        _active_files.add(os.path.realpath(path))


def _unmark_active(path):
    with _audio_lock:
        _active_files.discard(os.path.realpath(path))


def _is_active(real_path):
    with _audio_lock:
        return real_path in _active_files


def _remove_quiet(path):
    try:
        if path and os.path.isfile(path) and not os.path.islink(path):
            os.remove(path)
    except OSError:
        pass


def cleanup_audio(max_age_hours=None, audio_dir=None, now=None):
    """清理过期的 TTS 临时文件（K-14）。

    只删除「超过保留期、且当前没有被使用」的 tts_*.aiff / tts_*.wav 普通文件。
    返回 {"deleted", "freed_bytes", "skipped", "errors"}。
    """
    if max_age_hours is None:
        max_age_hours = TTS_KEEP_HOURS
    base = os.path.realpath(audio_dir or _audio_dir())
    now = time.time() if now is None else now
    cutoff = now - float(max_age_hours) * 3600.0
    stats = {"deleted": 0, "freed_bytes": 0, "skipped": 0, "errors": 0}

    try:
        entries = os.listdir(base)
    except OSError:
        return stats

    for name in entries:
        if not (name.startswith(_FILE_PREFIX) and name.endswith(_ALLOWED_EXTS)):
            continue
        path = os.path.join(base, name)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                stats["skipped"] += 1
                continue
            real = os.path.realpath(path)
            # 不信任名字：解析后必须仍在 audio 目录内（防止硬链接/异常挂载越界）
            if os.path.dirname(real) != base:
                stats["skipped"] += 1
                continue
            if _is_active(real):
                stats["skipped"] += 1
                continue
            st = os.stat(path)
            if st.st_mtime > cutoff:
                stats["skipped"] += 1
                continue
            size = st.st_size
            os.remove(path)
            stats["deleted"] += 1
            stats["freed_bytes"] += size
        except FileNotFoundError:
            continue
        except OSError:
            stats["errors"] += 1
    return stats


def _maybe_auto_cleanup():
    """合成前顺带清理，最多每 TTS_CLEANUP_INTERVAL 秒一次；失败不影响合成。"""
    global _last_cleanup
    now = time.time()
    with _audio_lock:
        if now - _last_cleanup < TTS_CLEANUP_INTERVAL:
            return
        _last_cleanup = now
    try:
        cleanup_audio()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 听力训练音频缓存（V1.1 Listening Agent V1.0）
# - 生成：say -> aiff -> afconvert -> wav，原子替换到 audio/listening/listen_<hash>_<rate>.wav
# - 缓存：同文本同语速同音色只生成一次；不放在 audio/ 顶层，K-14 的 cleanup_audio 不会误删
# - 清理：cleanup_listening_cache 按 TTL + 总容量上限清理，跳过正在生成的文件
# ---------------------------------------------------------------------------
def listening_audio_dir():
    d = os.path.join(_audio_dir(), "listening")
    os.makedirs(d, exist_ok=True)
    return d


def listening_audio_filename(text, rate, voice="Samantha"):
    key = f"{voice}|{int(rate)}|{(text or '').strip()}"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return f"{_LISTENING_PREFIX}{digest}_{int(rate)}.wav"


def ensure_listening_audio(text, rate, voice="Samantha"):
    """生成或复用听力音频 wav。返回 (path, err)。"""
    text = (text or "").strip()
    if not text:
        return None, "文本不能为空"
    try:
        rate = int(rate)
    except (TypeError, ValueError):
        return None, "语速参数不合法"
    d = listening_audio_dir()
    path = os.path.join(d, listening_audio_filename(text, rate, voice))
    if os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) > 0:
        try:
            os.utime(path, None)   # 刷新最后使用时间，作为容量清理依据
        except OSError:
            pass
        return path, None
    with _listening_gen_lock:
        if os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) > 0:
            return path, None
        _mark_active(path)
        tok = uuid.uuid4().hex[:10]
        tmp_aiff = os.path.join(d, f"tmp_listen_{tok}.aiff")
        tmp_wav = os.path.join(d, f"tmp_listen_{tok}.wav")
        try:
            subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", tmp_aiff, "--", text],
                           check=True, capture_output=True, timeout=30)
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", tmp_aiff, tmp_wav],
                           check=True, capture_output=True, timeout=20)
            if not os.path.isfile(tmp_wav) or os.path.getsize(tmp_wav) <= 0:
                return None, "音频生成失败"
            os.replace(tmp_wav, path)
            return path, None
        except Exception as e:
            return None, str(e)
        finally:
            _remove_quiet(tmp_aiff)
            _remove_quiet(tmp_wav)
            _unmark_active(path)


def cleanup_listening_cache(max_age_hours=None, max_total_mb=None, audio_dir=None, now=None):
    """清理听力音频缓存（audio/listening/listen_*.wav）。

    规则：跳过正在生成的文件（active）、符号链接、目录；超 TTL 删除；
    总量超过 max_total_mb 时按修改时间从旧到新继续删（不删 active）。
    返回 {"deleted", "freed_bytes", "skipped", "errors"}。
    """
    if max_age_hours is None:
        max_age_hours = LISTENING_KEEP_HOURS
    if max_total_mb is None:
        max_total_mb = LISTENING_MAX_MB
    base = os.path.realpath(os.path.join(audio_dir or _audio_dir(), "listening"))
    now = time.time() if now is None else now
    cutoff = now - float(max_age_hours) * 3600.0
    stats = {"deleted": 0, "freed_bytes": 0, "skipped": 0, "errors": 0}
    try:
        names = os.listdir(base)
    except OSError:
        return stats
    remain = []
    for name in names:
        if not (name.startswith(_LISTENING_PREFIX) and name.endswith(".wav")):
            continue
        path = os.path.join(base, name)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                stats["skipped"] += 1
                continue
            real = os.path.realpath(path)
            if os.path.dirname(real) != base:
                stats["skipped"] += 1
                continue
            if _is_active(real):
                stats["skipped"] += 1
                continue
            st = os.stat(path)
            if st.st_mtime <= cutoff:
                size = st.st_size
                os.remove(path)
                stats["deleted"] += 1
                stats["freed_bytes"] += size
            else:
                remain.append((st.st_mtime, st.st_size, path))
        except FileNotFoundError:
            continue
        except OSError:
            stats["errors"] += 1
    limit = max(0.0, float(max_total_mb)) * 1024 * 1024
    remain.sort(key=lambda x: x[0])
    total = sum(x[1] for x in remain)
    for mtime, size, path in remain:
        if total <= limit:
            break
        try:
            os.remove(path)
            stats["deleted"] += 1
            stats["freed_bytes"] += size
            total -= size
        except OSError:
            stats["errors"] += 1
    return stats


class TTSProvider:
    """语音合成：macOS say 命令。"""

    def __init__(self, voice="Samantha"):
        self.voice = voice  # Samantha 为清晰的美式女声，适合教学

    def available(self):
        return shutil_which("say") is not None

    def _synthesize_raw(self, text, rate=170, out_ext="aiff"):
        """生成临时音频文件；期间登记为 active，调用方负责解除标记并清理。"""
        text = (text or "").strip()
        if not text:
            return None, "文本不能为空"
        d = _audio_dir()
        filename = f"tts_{uuid.uuid4().hex[:10]}.{out_ext}"
        path = os.path.join(d, filename)
        _mark_active(path)
        # -r 语速（字/分钟），-v 音色，-o 输出文件；-- 之后全部当文本，
        # 防止文本以 "-" 开头被 say 当成选项（K-14 附带加固）
        cmd = ["say", "-v", self.voice, "-r", str(rate), "-o", path, "--", text]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=30)
        except Exception as e:
            _remove_quiet(path)
            _unmark_active(path)
            return None, str(e)
        if os.path.exists(path):
            return path, None
        _unmark_active(path)
        return None, "合成失败"

    def synthesize(self, text, rate=170, out_ext="aiff"):
        """
        将文字合成为语音，返回音频文件路径（临时文件，调用方应尽快使用/删除）。
        rate：语速，默认 170（say 默认 175 左右；数值越小越慢）。
        放慢语速用更小的 rate（如 140）。
        新文件在保留期（TTS_KEEP_HOURS）内不会被清理删掉。
        """
        _maybe_auto_cleanup()
        path, err = self._synthesize_raw(text, rate, out_ext)
        if path:
            _unmark_active(path)
        return path, err

    def synthesize_to_base64(self, text, rate=170):
        """合成并返回 base64 音频（含 data URI），便于前端直接播放。

        读完音频后立即删除本次生成的 .aiff 与 .wav 中间文件（K-14）。
        """
        _maybe_auto_cleanup()
        path, err = self._synthesize_raw(text, rate)
        if path is None:
            return None, err
        wav_path = path.rsplit(".", 1)[0] + ".wav"
        try:
            # aiff 在浏览器可能不兼容，转成 wav 更稳妥（用 afconvert）
            if self._to_wav(path, wav_path):
                _mark_active(wav_path)
                with open(wav_path, "rb") as f:
                    data = f.read()
                return "data:audio/wav;base64," + base64.b64encode(data).decode(), None
            with open(path, "rb") as f:
                data = f.read()
            return "data:audio/aiff;base64," + base64.b64encode(data).decode(), None
        except Exception as e:
            return None, str(e)
        finally:
            # 读取/编码完成后才删除；即使删除失败，也已解除 active 标记，
            # 超过保留期后由 cleanup_audio 兜底清理。
            _remove_quiet(path)
            _unmark_active(path)
            _remove_quiet(wav_path)
            _unmark_active(wav_path)

    def _to_wav(self, src, dst):
        try:
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", src, dst],
                           check=True, capture_output=True, timeout=20)
            return os.path.exists(dst)
        except Exception:
            return False


def shutil_which(name):
    import shutil
    return shutil.which(name)


class ASRProvider:
    """
    语音识别接口（预留）。
    当前返回 None（未接入），由上层引导用户用文字输入。
    后续接入示例：
        def recognize(self, audio_bytes, lang="en"):
            # 调用本地 Whisper（whisper.cpp）或云端 ASR
            return text
    """

    def available(self):
        return False

    def recognize(self, audio_bytes, lang="en"):
        """返回识别文本；未接入时返回 None。"""
        return None


tts = TTSProvider()
asr = ASRProvider()


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 2 and sys.argv[1] == "--cleanup":
        hours = float(sys.argv[2]) if len(sys.argv) > 2 else TTS_KEEP_HOURS
        # 保持 V1.1 原有顶层字段（deleted/freed_bytes/skipped/errors）兼容，
        # 额外增加 listening 字段报告听力缓存清理结果
        out = cleanup_audio(hours)
        out["listening"] = cleanup_listening_cache()
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("用法：python3 voice_service.py --cleanup [TTS保留小时数]")