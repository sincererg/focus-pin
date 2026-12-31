"""focus-pin v3 语音转写（ASR）与字幕时间轴对齐模块。

借鉴 GitHub 同类开源方案（BiliNote / lecture-to-notes / video2doc）的语音处理思路：
1. 导入本模块仅需 Python 3 标准库，无强制第三方依赖
2. 支持解析标准 .srt / .vtt 字幕，以及 `[00:12] 文本` 形式的时间戳逐字稿
3. 自动探测本地 faster-whisper / openai-whisper 或云端 OpenAI Whisper API
4. 按每帧时间区间 [startSec, endSec] 把老师说的话精准挂载到对应关键帧
"""

import importlib.util
import json
import mimetypes
import os
import re
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


def detect_asr_engines() -> Dict[str, bool]:
    """探测当前环境可用的语音识别与字幕处理能力。"""
    return {
        "fasterWhisper": importlib.util.find_spec("faster_whisper") is not None,
        "openaiWhisper": importlib.util.find_spec("whisper") is not None,
        "openaiApi": bool(os.getenv("OPENAI_API_KEY", "").strip()),
        "geminiApi": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "srtImport": True,
    }


def _timecode_to_seconds(tc: str) -> float:
    """将 HH:MM:SS,mmm / HH:MM:SS.mmm / MM:SS 转换为秒数。"""
    cleaned = tc.strip().replace(",", ".")
    parts = cleaned.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return max(0.0, float(cleaned))
    except ValueError:
        return 0.0


def parse_srt_or_vtt(subtitle_text: str) -> List[Dict[str, Any]]:
    """解析 .srt、.vtt 字幕或 `[MM:SS] 文本` 格式的逐字稿。

    返回：[{"start": float, "end": float, "text": str}, ...]
    """
    raw = (subtitle_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return []

    # 去除 WebVTT 文件头
    if raw.upper().startswith("WEBVTT"):
        raw = re.sub(r"^WEBVTT[^\n]*\n+", "", raw, flags=re.IGNORECASE).strip()

    segments: List[Dict[str, Any]] = []

    # 1. 标准 SRT / VTT 时间轴格式：00:00:12,000 --> 00:00:18,500
    if "-->" in raw:
        blocks = re.split(r"\n\s*\n", raw)
        arrow_re = re.compile(
            r"(\d{1,2}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?)\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?)"
        )
        for block in blocks:
            lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
            if not lines:
                continue
            time_idx = -1
            match = None
            for i, ln in enumerate(lines):
                m = arrow_re.search(ln)
                if m:
                    time_idx = i
                    match = m
                    break
            if time_idx == -1 or match is None:
                continue
            start_s = _timecode_to_seconds(match.group(1))
            end_s = max(start_s, _timecode_to_seconds(match.group(2)))
            text = " ".join(lines[time_idx + 1 :]).strip()
            # 移除常见的 <i> / <c> 等内联字幕标签
            text = re.sub(r"<[^>]+>", "", text).strip()
            if text:
                segments.append({"start": round(start_s, 2), "end": round(end_s, 2), "text": text})
        if segments:
            return segments

    # 2. 简化时间戳逐字稿：[00:12] 文本 或 00:12 文本
    line_re = re.compile(r"^[\[\(]?(\d{1,2}:\d{2}(?::\d{2})?)[\]\)]?\s*[-—:：]?\s*(.+)$")
    parsed_lines: List[Dict[str, Any]] = []
    for ln in raw.split("\n"):
        s = ln.strip()
        if not s:
            continue
        m = line_re.match(s)
        if m:
            t = _timecode_to_seconds(m.group(1))
            parsed_lines.append({"start": round(t, 2), "end": round(t + 8.0, 2), "text": m.group(2).strip()})
        elif parsed_lines:
            parsed_lines[-1]["text"] += " " + s
        else:
            parsed_lines.append({"start": 0.0, "end": 10.0, "text": s})

    # 用下一句的开始时间修正上一句的结束时间
    for i in range(len(parsed_lines) - 1):
        if parsed_lines[i + 1]["start"] > parsed_lines[i]["start"]:
            parsed_lines[i]["end"] = parsed_lines[i + 1]["start"]
    return parsed_lines


def align_transcript_to_frames(
    segments: List[Dict[str, Any]],
    frames: List[Dict[str, Any]],
    duration: float = 0.0,
) -> List[Dict[str, Any]]:
    """根据每帧时间区间 [startSec, endSec]，把对应时间段的语音文本挂载到帧上。"""
    if not frames:
        return []

    sorted_frames = [dict(f) for f in frames]
    total = len(sorted_frames)

    # 若帧本身没有 startSec / endSec，则用相邻帧时间戳自动切分
    for i, f in enumerate(sorted_frames):
        ts = float(f.get("timestamp", 0.0))
        if f.get("startSec") is None:
            if i == 0:
                f["startSec"] = 0.0
            else:
                prev_ts = float(sorted_frames[i - 1].get("timestamp", 0.0))
                f["startSec"] = round((prev_ts + ts) / 2.0, 2)
        if f.get("endSec") is None:
            if i < total - 1:
                next_ts = float(sorted_frames[i + 1].get("timestamp", ts + 10.0))
                f["endSec"] = round((ts + next_ts) / 2.0, 2)
            else:
                max_seg_end = max((float(s.get("end", 0.0)) for s in segments), default=0.0)
                f["endSec"] = round(max(duration, ts + 15.0, max_seg_end), 2)

    for f in sorted_frames:
        fs = float(f.get("startSec", 0.0))
        fe = float(f.get("endSec", fs + 10.0))
        matched: List[str] = []
        for seg in segments:
            ss = float(seg.get("start", 0.0))
            se = float(seg.get("end", ss))
            # 与帧区间有交集或中点落入区间即视为该帧对应讲解
            mid = (ss + se) / 2.0
            if (ss < fe and se > fs) or (fs <= mid <= fe):
                txt = str(seg.get("text", "")).strip()
                if txt:
                    matched.append(txt)
        f["speechSegment"] = " ".join(matched).strip()
    return sorted_frames


def _call_openai_whisper_api(video_path: Path) -> List[Dict[str, Any]]:
    """调用 OpenAI 兼容 /audio/transcriptions 接口转写带时间戳字幕。"""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未配置 OPENAI_API_KEY。")
    base_url = (os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip() or "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_ASR_MODEL", "whisper-1").strip() or "whisper-1"
    url = f"{base_url}/audio/transcriptions"

    boundary = f"----FocusPin{uuid.uuid4().hex}"
    mime_type = mimetypes.guess_type(str(video_path))[0] or "application/octet-stream"
    file_bytes = video_path.read_bytes()

    parts: List[bytes] = []
    for name, value in [("model", model), ("response_format", "srt")]:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{video_path.name}"\r\n'
        f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8")
        + file_bytes
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    body = b"".join(parts)

    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            srt_text = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")[:240]
        raise RuntimeError(f"OpenAI Whisper API 失败（HTTP {err.code}）：{detail}") from err
    return parse_srt_or_vtt(srt_text)


def transcribe_video(video_path: str, engine: str = "auto", model_size: str = "small") -> Dict[str, Any]:
    """将本地视频语音转写为带时间戳字幕片段。"""
    src = Path(video_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"找不到视频文件：{src}")

    caps = detect_asr_engines()
    chosen = engine.strip().lower()
    if chosen == "auto":
        if caps["fasterWhisper"]:
            chosen = "faster-whisper"
        elif caps["openaiWhisper"]:
            chosen = "whisper"
        elif caps["openaiApi"]:
            chosen = "openai-api"
        else:
            raise RuntimeError(
                "未检测到可用的语音转写引擎（ASR）。\n"
                "可选方案：\n"
                "1. 安装本地离线转写（推荐）：pip install -r requirements-video.txt\n"
                "2. 或在 .env 中配置 OPENAI_API_KEY 调用 Whisper API\n"
                "3. 或使用 --srt <字幕.srt> 参数，或在网页端直接粘贴/导入 .srt / .vtt 字幕！"
            )

    if chosen == "faster-whisper":
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        raw_segments, _info = model.transcribe(str(src), vad_filter=True)
        segments = [
            {"start": round(float(s.start), 2), "end": round(float(s.end), 2), "text": s.text.strip()}
            for s in raw_segments
            if s.text and s.text.strip()
        ]
    elif chosen == "whisper":
        import whisper  # type: ignore

        model = whisper.load_model(model_size)
        result = model.transcribe(str(src))
        segments = [
            {"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2), "text": str(s["text"]).strip()}
            for s in result.get("segments", [])
            if str(s.get("text", "")).strip()
        ]
    elif chosen == "openai-api":
        segments = _call_openai_whisper_api(src)
    else:
        raise RuntimeError(f"不支持的 ASR 引擎：{chosen}")

    full_text = "\n".join(
        f"[{_format_mmss(s['start'])}] {s['text']}" for s in segments
    )
    return {
        "engine": chosen,
        "segmentCount": len(segments),
        "segments": segments,
        "transcript": full_text,
    }


def _format_mmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"
