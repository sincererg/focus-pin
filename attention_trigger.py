"""focus-pin v3.2 零 Token 多模态注意力预处理器（纯 Python 3 标准库 + FFmpeg）。

目标：解决「把整段视频一帧帧送进大模型消耗大量无用 Token」的痛点。
工作原理（预处理阶段消耗 0 LLM Token）：
1. 视觉变化信号（Visual Scene Curve）：FFmpeg 单遍扫描全片每 2s 的场景变化分，不落地废图。
2. 声学语调/能量信号（Acoustic Prosody）：FFmpeg 抽取 8kHz 单声道 WAV，纯 Python 计算
   短时能量（RMS）与过零率（ZCR），自动检测：
   - 语调/音量突增（老师加重语气强调核心点）
   - 停顿后新起句（沉默 ≥1.5s 后突然开口开启新要点）
   - 低能量且无画面变化的垃圾片段（junkSegments）
3. 关键词提示信号（Keyword Cue Trigger）：支持可选 .srt/.vtt/[MM:SS] 字幕，命中高频提示词加权。
4. 多模态融合 + 时间轴 NMS 去重：只导出少量高价值稳定关键帧，并量化视觉 Token 节省比例。
"""

import argparse
import json
import math
import os
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from audio_asr import parse_srt_or_vtt

# 默认教学/复盘高频关键词库
DEFAULT_KEYWORDS = [
    "注意", "重点", "关键", "核心", "记住", "结论", "秒解", "总结", "规律",
    "口诀", "易错", "难点", "拐点", "突破", "背离", "止盈", "止损", "开仓",
    "平仓", "滚仓", "所以", "因此", "一定", "必须", "千万", "下面看",
    "important", "key point", "summary", "remember", "notice", "therefore",
]

# 每帧按常见多模态模型约 258 visual tokens 估算（用于量化预筛前后节省对比）
ESTIMATED_TOKENS_PER_FRAME = 258


def _find_ffmpeg_exe(name: str = "ffmpeg") -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    local_app = os.getenv("LOCALAPPDATA")
    if local_app:
        pkg_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if pkg_root.is_dir():
            for exe in pkg_root.glob(f"Gyan.FFmpeg*/**/{name}.exe"):
                return str(exe)
    return None


def format_timestamp(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _probe_duration(video_path: Path, ffprobe_exe: Optional[str]) -> float:
    if not ffprobe_exe:
        return 0.0
    cmd = [
        ffprobe_exe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return max(0.0, float((proc.stdout or "").strip()))
    except ValueError:
        return 0.0


def _scan_visual_scene_curve(
    video_path: Path,
    ffmpeg_exe: str,
    sample_fps: float = 0.5,
) -> Tuple[List[Tuple[float, float]], float]:
    """FFmpeg 单遍扫描全片场景变化分，不保存任何废帧。"""
    cmd = [
        ffmpeg_exe,
        "-hide_banner",
        "-i",
        str(video_path),
        "-vf",
        f"fps={sample_fps:.3f},select='gte(scene,0)',metadata=print:file=-",
        "-an",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore", check=False)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")

    points: List[Tuple[float, float]] = []
    cur_t: Optional[float] = None
    pts_re = re.compile(r"pts_time:([0-9.]+)")
    score_re = re.compile(r"lavfi\.scene_score=([0-9.]+)")
    for line in combined.splitlines():
        mp = pts_re.search(line)
        if mp:
            cur_t = float(mp.group(1))
        ms = score_re.search(line)
        if ms and cur_t is not None:
            points.append((cur_t, float(ms.group(1))))
            cur_t = None

    max_t = max((t for t, _ in points), default=0.0)
    return points, max_t


def _extract_audio_prosody(
    video_path: Path,
    ffmpeg_exe: str,
    duration_sec: int,
) -> Tuple[List[float], List[bool], List[str]]:
    """抽取 8kHz 单声道 WAV，纯 Python 计算每秒声学语调/能量变化分与静音标记。"""
    prosody = [0.0] * duration_sec
    is_silent = [True] * duration_sec
    reasons = [""] * duration_sec

    with tempfile.TemporaryDirectory(prefix="focus_pin_audio_") as tmp_dir:
        wav_path = Path(tmp_dir) / "audio.wav"
        cmd = [
            ffmpeg_exe,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-acodec",
            "pcm_s16le",
            str(wav_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size < 100:
            return prosody, [False] * duration_sec, reasons

        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)

    sample_count = len(raw) // 2
    if sample_count < sr:
        return prosody, [False] * duration_sec, reasons

    # 以 0.5 秒窗口统计 RMS 与过零率（ZCR）
    win_len = max(1, sr // 2)
    win_rms: List[float] = []
    win_zcr: List[float] = []
    for offset in range(0, sample_count - win_len + 1, win_len):
        byte_off = offset * 2
        samples = struct.unpack_from(f"<{win_len}h", raw, byte_off)
        sq_sum = 0.0
        zero_cross = 0
        prev = samples[0]
        for s in samples:
            sq_sum += s * s
            if (s >= 0 and prev < 0) or (s < 0 and prev >= 0):
                zero_cross += 1
            prev = s
        rms = math.sqrt(sq_sum / win_len) / 32768.0
        zcr = zero_cross / win_len
        win_rms.append(rms)
        win_zcr.append(zcr)

    if not win_rms:
        return prosody, [False] * duration_sec, reasons

    mean_rms = statistics.fmean(win_rms)
    std_rms = statistics.pstdev(win_rms) or 1e-6
    mean_zcr = statistics.fmean(win_zcr)
    std_zcr = statistics.pstdev(win_zcr) or 1e-6
    # 自适应静音阈值（兼顾安静录音与底噪）
    sorted_rms = sorted(win_rms)
    noise_floor = sorted_rms[int(len(sorted_rms) * 0.15)]
    silence_thr = max(noise_floor * 1.8, mean_rms * 0.25, 0.008)

    silent_streak = 0
    for wi, (rms, zcr) in enumerate(zip(win_rms, win_zcr)):
        sec = min(duration_sec - 1, wi // 2)
        silent_now = rms < silence_thr
        if not silent_now:
            is_silent[sec] = False

        z_rms = max(0.0, (rms - mean_rms) / std_rms)
        z_zcr = max(0.0, abs(zcr - mean_zcr) / std_zcr)
        # 融合音量突增与语调/语速突变
        raw_score = 0.65 * min(1.0, z_rms / 3.0) + 0.35 * min(1.0, z_zcr / 3.0)

        tag = ""
        if z_rms >= 1.5 and z_zcr >= 1.0:
            tag = f"语调音量突增 +{z_rms:.1f}σ"
        elif z_rms >= 1.8:
            tag = f"音量加重 +{z_rms:.1f}σ"
        elif z_zcr >= 2.0 and not silent_now:
            tag = f"语速/音调突变 +{z_zcr:.1f}σ"

        # 停顿 ≥1.5 秒（3 个 0.5s 窗口）后重新开口，通常代表新要点/板书切换
        if not silent_now and silent_streak >= 3:
            raw_score = min(1.0, raw_score + 0.45)
            tag = tag or f"停顿 {silent_streak * 0.5:.1f}s 后新起句"

        if raw_score > prosody[sec]:
            prosody[sec] = round(raw_score, 4)
            if tag:
                reasons[sec] = tag

        silent_streak = silent_streak + 1 if silent_now else 0

    return prosody, is_silent, reasons


def _score_keywords_curve(
    segments: List[Dict[str, Any]],
    duration_sec: int,
    keywords: List[str],
) -> Tuple[List[float], List[List[str]], List[str]]:
    kw_scores = [0.0] * duration_sec
    kw_hits: List[List[str]] = [[] for _ in range(duration_sec)]
    speech_at_sec = [""] * duration_sec

    norm_keywords = [k.strip().lower() for k in keywords if k.strip()]
    for seg in segments:
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        start_i = max(0, min(duration_sec - 1, int(seg.get("start", 0))))
        end_i = max(start_i + 1, min(duration_sec, int(math.ceil(seg.get("end", start_i + 1)))))
        lower = text.lower()
        hits = [k for k in norm_keywords if k in lower]
        score = min(1.0, 0.55 + 0.2 * max(0, len(hits) - 1)) if hits else 0.0
        for s in range(start_i, end_i):
            if text not in speech_at_sec[s]:
                speech_at_sec[s] = (speech_at_sec[s] + " " + text).strip()
            if score > kw_scores[s]:
                kw_scores[s] = round(score, 4)
            if hits:
                for h in hits:
                    if h not in kw_hits[s]:
                        kw_hits[s].append(h)
    return kw_scores, kw_hits, speech_at_sec


def _find_junk_segments(
    visual: List[float],
    is_silent: List[bool],
    kw_scores: List[float],
    min_len_sec: int = 4,
) -> List[Dict[str, Any]]:
    """识别静音且画面无明显变化、无关键词命中的低价值垃圾片段。"""
    junk: List[Dict[str, Any]] = []
    start: Optional[int] = None
    total = len(visual)
    for t in range(total):
        low_value = is_silent[t] and visual[t] < 0.08 and kw_scores[t] == 0.0
        if low_value and start is None:
            start = t
        elif not low_value and start is not None:
            if t - start >= min_len_sec:
                junk.append(
                    {
                        "start": start,
                        "end": t,
                        "startLabel": format_timestamp(start),
                        "endLabel": format_timestamp(t),
                        "durationSec": t - start,
                        "reason": "静音且画面静止无关键词",
                    }
                )
            start = None
    if start is not None and total - start >= min_len_sec:
        junk.append(
            {
                "start": start,
                "end": total,
                "startLabel": format_timestamp(start),
                "endLabel": format_timestamp(total),
                "durationSec": total - start,
                "reason": "静音且画面静止无关键词",
            }
        )
    return junk


def _temporal_nms_select(
    fused: List[float],
    max_frames: int,
    min_gap_sec: int,
) -> List[int]:
    """时间轴非极大值抑制（NMS）：每段高注意力窗口只取峰值秒数，杜绝扎堆重复。"""
    if not fused:
        return []
    ranked = sorted(range(len(fused)), key=lambda t: fused[t], reverse=True)
    selected: List[int] = []
    for t in ranked:
        if len(selected) >= max_frames:
            break
        if all(abs(t - s) >= min_gap_sec for s in selected):
            selected.append(t)
    # 确保开头前 15 秒内至少保留 1 帧作为题目/背景锚点
    if selected and min(selected) > 20 and len(fused) > 5:
        best_intro = max(range(min(15, len(fused))), key=lambda t: fused[t])
        if all(abs(best_intro - s) >= min_gap_sec // 2 for s in selected):
            if len(selected) >= max_frames:
                selected.pop()
            selected.append(best_intro)
    return sorted(selected)


def _export_frame_jpg(ffmpeg_exe: str, video_path: Path, timestamp: float, out_path: Path) -> None:
    cmd = [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{max(0.0, timestamp):.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        "scale='min(960,iw)':-2",
        "-q:v",
        "4",
        str(out_path),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=False)


def _downsample_curve(
    visual: List[float],
    prosody: List[float],
    keyword: List[float],
    fused: List[float],
    target_points: int = 80,
) -> List[Dict[str, Any]]:
    total = len(fused)
    if total == 0:
        return []
    step = max(1, total // target_points)
    curve: List[Dict[str, Any]] = []
    for i in range(0, total, step):
        seg = slice(i, min(total, i + step))
        curve.append(
            {
                "t": i,
                "label": format_timestamp(i),
                "visual": round(max(visual[seg]), 3),
                "prosody": round(max(prosody[seg]), 3),
                "keyword": round(max(keyword[seg]), 3),
                "fused": round(max(fused[seg]), 3),
            }
        )
    return curve


def _build_prefilter_markdown(manifest: Dict[str, Any]) -> str:
    sav = manifest["tokenSavings"]
    lines = [
        f"# 注意力预筛选报告：{manifest['videoName']}",
        "",
        (
            f"> 耗时：`{manifest['elapsedSec']}s` ｜ 全片时长：`{format_timestamp(manifest['duration'])}` ｜ "
            f"精选关键帧：`{len(manifest['selectedFrames'])}` 张（原 1 FPS 约 `{sav['baselineFrames1Fps']}` 帧）｜ "
            f"**视觉 Token 节省：`{sav['tokenSavedPercent']}%`** ｜ 消除垃圾时间：`{sav['junkRemovedSec']}s`（`{sav['junkRemovedPercent']}%`）"
        ),
        "",
        "## 高价值关键帧清单（仅把以下帧送入大模型分析）",
        "",
    ]
    for f in manifest["selectedFrames"]:
        reasons = " / ".join(f["triggerReasons"]) or "高注意力峰值"
        lines.append(
            f"{f['id']}. **`[{f['timestampLabel']}]`** 总分 `{f['attentionScore']:.2f}` "
            f"（视觉 `{f['visualScore']:.2f}` · 语调 `{f['prosodyScore']:.2f}` · 关键词 `{f['keywordScore']:.2f}`）— {reasons}"
        )
        if f.get("speechSegment"):
            lines.append(f"   - 对应口述：{f['speechSegment']}")
    if manifest["junkSegments"]:
        lines.extend(["", "## 已过滤的垃圾/低价值片段", ""])
        for j in manifest["junkSegments"][:12]:
            lines.append(
                f"- `{j['startLabel']} – {j['endLabel']}`（{j['durationSec']}s）：{j['reason']}"
            )
    return "\n".join(lines).rstrip() + "\n"


def run_attention_prefilter(
    video_path: str,
    out_dir: str = "keyframes",
    max_frames: int = 8,
    min_gap_sec: int = 12,
    srt_path: Optional[str] = None,
    keywords: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """执行零 Token 三信号本地注意力预筛选并导出精选高价值关键帧。"""
    t0 = time.perf_counter()
    src = Path(video_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"找不到视频文件：{src}")

    ffmpeg_exe = _find_ffmpeg_exe("ffmpeg")
    ffprobe_exe = _find_ffmpeg_exe("ffprobe")
    if not ffmpeg_exe:
        raise RuntimeError(
            "未检测到 FFmpeg。请先运行 winget install Gyan.FFmpeg 安装后重试。"
        )

    duration = _probe_duration(src, ffprobe_exe)
    visual_pts, max_pts_t = _scan_visual_scene_curve(src, ffmpeg_exe, sample_fps=0.5)
    if duration <= 0:
        duration = max(1.0, max_pts_t)
    dur_sec = max(1, int(math.ceil(duration)))

    # 1. 视觉变化信号映射到 1s 网格
    visual = [0.0] * dur_sec
    for t, sc in visual_pts:
        idx = max(0, min(dur_sec - 1, int(round(t))))
        norm_sc = min(1.0, sc * 2.2)
        if norm_sc > visual[idx]:
            visual[idx] = round(norm_sc, 4)

    # 2. 声学语调/音量/停顿信号
    prosody, is_silent, prosody_reasons = _extract_audio_prosody(src, ffmpeg_exe, dur_sec)

    # 3. 关键词提示信号（可选字幕）
    segments: List[Dict[str, Any]] = []
    if srt_path:
        sub_p = Path(srt_path).expanduser().resolve()
        if sub_p.is_file():
            segments = parse_srt_or_vtt(sub_p.read_text(encoding="utf-8", errors="ignore"))
    kw_list = keywords if keywords else DEFAULT_KEYWORDS
    kw_scores, kw_hits, speech_at_sec = _score_keywords_curve(segments, dur_sec, kw_list)

    # 4. 多模态加权融合
    has_subtitles = len(segments) > 0
    fused = [0.0] * dur_sec
    for t in range(dur_sec):
        if has_subtitles:
            val = 0.40 * visual[t] + 0.30 * prosody[t] + 0.30 * kw_scores[t]
        else:
            val = 0.55 * visual[t] + 0.45 * prosody[t]
        # 垃圾静音帧适当压低权重，确保算力只投向高信息密度片段
        if is_silent[t] and visual[t] < 0.08 and kw_scores[t] == 0.0:
            val *= 0.25
        fused[t] = round(min(1.0, val), 4)

    # 5. 识别垃圾片段 + 时间轴 NMS 选帧
    junk_segments = _find_junk_segments(visual, is_silent, kw_scores, min_len_sec=4)
    selected_secs = _temporal_nms_select(fused, max_frames=max(1, max_frames), min_gap_sec=max(3, min_gap_sec))

    # 6. 精准导出精选 JPG
    target_dir = Path(out_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    selected_frames: List[Dict[str, Any]] = []
    for idx, sec in enumerate(selected_secs, start=1):
        ts_label = format_timestamp(sec)
        safe_ts = ts_label.replace(":", "-")
        fname = f"attn_{idx:02d}_{safe_ts}.jpg"
        fpath = target_dir / fname
        _export_frame_jpg(ffmpeg_exe, src, float(sec), fpath)

        reasons: List[str] = []
        if visual[sec] >= 0.16:
            reasons.append(f"画面突变 {visual[sec]:.2f}")
        elif visual[sec] >= 0.08:
            reasons.append(f"画面变化 {visual[sec]:.2f}")
        if prosody_reasons[sec]:
            reasons.append(prosody_reasons[sec])
        elif prosody[sec] >= 0.35:
            reasons.append(f"语调/能量抬升 {prosody[sec]:.2f}")
        if kw_hits[sec]:
            reasons.append("关键词命中：" + "、".join(kw_hits[sec][:3]))
        if not reasons:
            reasons.append("开篇/锚点关键帧")

        selected_frames.append(
            {
                "id": idx,
                "timestamp": float(sec),
                "timestampLabel": ts_label,
                "attentionScore": fused[sec],
                "visualScore": visual[sec],
                "prosodyScore": prosody[sec],
                "keywordScore": kw_scores[sec],
                "triggerReasons": reasons,
                "matchedKeywords": kw_hits[sec],
                "speechSegment": speech_at_sec[sec],
                "fileName": fname,
                "imagePath": str(fpath),
            }
        )

    baseline_frames = dur_sec
    junk_sec = sum(j["durationSec"] for j in junk_segments)
    saved_frames = max(0, baseline_frames - len(selected_frames))
    saved_pct = round((saved_frames / max(1, baseline_frames)) * 100.0, 2)
    junk_pct = round((junk_sec / max(1, dur_sec)) * 100.0, 2)

    manifest: Dict[str, Any] = {
        "videoName": src.name,
        "videoPath": str(src),
        "duration": round(duration, 2),
        "elapsedSec": round(time.perf_counter() - t0, 2),
        "hasSubtitles": has_subtitles,
        "weights": {"visual": 0.40, "prosody": 0.30, "keyword": 0.30}
        if has_subtitles
        else {"visual": 0.55, "prosody": 0.45, "keyword": 0.0},
        "outputDir": str(target_dir),
        "tokenSavings": {
            "baselineFrames1Fps": baseline_frames,
            "selectedFrames": len(selected_frames),
            "baselineVisualTokens": baseline_frames * ESTIMATED_TOKENS_PER_FRAME,
            "selectedVisualTokens": len(selected_frames) * ESTIMATED_TOKENS_PER_FRAME,
            "savedVisualTokens": saved_frames * ESTIMATED_TOKENS_PER_FRAME,
            "tokenSavedPercent": saved_pct,
            "junkRemovedSec": junk_sec,
            "junkRemovedPercent": junk_pct,
            "llmTokensUsedInPrefilter": 0,
        },
        "selectedFrames": selected_frames,
        "junkSegments": junk_segments,
        "timelineCurve": _downsample_curve(visual, prosody, kw_scores, fused, target_points=80),
    }

    (target_dir / "attention_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (target_dir / "summary.md").write_text(
        _build_prefilter_markdown(manifest), encoding="utf-8"
    )
    return manifest


def run_demo_prefilter(out_dir: str = "keyframes") -> Dict[str, Any]:
    """免视频快速演示注意力预筛选输出结构。"""
    target_dir = Path(out_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    demo_frames = [
        {
            "id": 1, "timestamp": 12.0, "timestampLabel": "00:12",
            "attentionScore": 0.91, "visualScore": 0.88, "prosodyScore": 0.72, "keywordScore": 0.90,
            "triggerReasons": ["画面突变 0.88", "停顿 2.0s 后新起句", "关键词命中：注意"],
            "matchedKeywords": ["注意"], "speechSegment": "注意看黑板上的这道题，求 M+m。",
            "fileName": "demo-board-1.svg", "imagePath": str(BASE_DIR / "web" / "demo-board-1.svg"),
        },
        {
            "id": 2, "timestamp": 66.0, "timestampLabel": "01:06",
            "attentionScore": 0.84, "visualScore": 0.76, "prosodyScore": 0.68, "keywordScore": 0.55,
            "triggerReasons": ["画面突变 0.76", "语调音量突增 +2.1σ", "关键词命中：关键"],
            "matchedKeywords": ["关键"], "speechSegment": "最关键的一步：分离常数得到 1 + 2x/(x²+1)。",
            "fileName": "demo-board-3.svg", "imagePath": str(BASE_DIR / "web" / "demo-board-3.svg"),
        },
        {
            "id": 3, "timestamp": 102.0, "timestampLabel": "01:42",
            "attentionScore": 0.95, "visualScore": 0.81, "prosodyScore": 0.92, "keywordScore": 0.95,
            "triggerReasons": ["画面突变 0.81", "语调音量突增 +2.8σ", "关键词命中：秒解"],
            "matchedKeywords": ["秒解"], "speechSegment": "圈出来的这一块是奇函数，看出来就能秒解！",
            "fileName": "demo-board-4.svg", "imagePath": str(BASE_DIR / "web" / "demo-board-4.svg"),
        },
        {
            "id": 4, "timestamp": 170.0, "timestampLabel": "02:50",
            "attentionScore": 0.89, "visualScore": 0.70, "prosodyScore": 0.75, "keywordScore": 0.90,
            "triggerReasons": ["画面变化 0.70", "音量加重 +2.2σ", "关键词命中：总结、口诀"],
            "matchedKeywords": ["总结", "口诀"], "speechSegment": "总结口诀：中心对称 (a,b) 则 M+m = 2b。",
            "fileName": "demo-board-5.svg", "imagePath": str(BASE_DIR / "web" / "demo-board-5.svg"),
        },
    ]
    manifest = {
        "videoName": "demo-lecture.mp4（零 Token 预筛选演示）",
        "videoPath": "",
        "duration": 173.0,
        "elapsedSec": 0.01,
        "hasSubtitles": True,
        "weights": {"visual": 0.40, "prosody": 0.30, "keyword": 0.30},
        "outputDir": str(target_dir),
        "tokenSavings": {
            "baselineFrames1Fps": 173,
            "selectedFrames": 4,
            "baselineVisualTokens": 173 * ESTIMATED_TOKENS_PER_FRAME,
            "selectedVisualTokens": 4 * ESTIMATED_TOKENS_PER_FRAME,
            "savedVisualTokens": 169 * ESTIMATED_TOKENS_PER_FRAME,
            "tokenSavedPercent": 97.69,
            "junkRemovedSec": 42,
            "junkRemovedPercent": 24.28,
            "llmTokensUsedInPrefilter": 0,
        },
        "selectedFrames": demo_frames,
        "junkSegments": [
            {"start": 40, "end": 58, "startLabel": "00:40", "endLabel": "00:58", "durationSec": 18, "reason": "静音且画面静止无关键词"},
            {"start": 128, "end": 152, "startLabel": "02:08", "endLabel": "02:32", "durationSec": 24, "reason": "静音且画面静止无关键词"},
        ],
        "timelineCurve": [],
    }
    (target_dir / "attention_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (target_dir / "summary.md").write_text(
        _build_prefilter_markdown(manifest), encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="focus-pin v3.2 零 Token 多模态注意力预处理器（视觉突变 + 语调能量 + 关键词）"
    )
    parser.add_argument("video", nargs="?", help="本地视频文件路径")
    parser.add_argument("--out", default="keyframes", help="精选关键帧输出目录")
    parser.add_argument("--max-frames", type=int, default=8, help="最多保留的高价值帧数（默认 8）")
    parser.add_argument("--min-gap", type=int, default=12, help="NMS 最小间隔秒数（默认 12）")
    parser.add_argument("--srt", default=None, help="可选字幕文件路径（.srt / .vtt / 时间戳文本）")
    parser.add_argument("--keywords", default=None, help="可选自定义关键词（逗号分隔）")
    parser.add_argument("--demo", action="store_true", help="免视频输出预筛选示例报告")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式（供 MCP / 插件调用）")
    args = parser.parse_args()

    try:
        if args.demo:
            manifest = run_demo_prefilter(out_dir=args.out)
        elif args.video:
            kws = [k.strip() for k in args.keywords.split(",")] if args.keywords else None
            manifest = run_attention_prefilter(
                video_path=args.video,
                out_dir=args.out,
                max_frames=max(1, args.max_frames),
                min_gap_sec=max(3, args.min_gap),
                srt_path=args.srt,
                keywords=kws,
            )
        else:
            parser.print_help()
            sys.exit(2)
    except Exception as err:
        if args.json:
            print(json.dumps({"error": str(err)}, ensure_ascii=False))
        else:
            print(f"[错误] {err}", file=sys.stderr)
        sys.exit(1)

    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        sav = manifest["tokenSavings"]
        print(f"已完成零 Token 注意力预筛选（耗时 {manifest['elapsedSec']}s）")
        print(
            f"精选帧数：{sav['selectedFrames']} / {sav['baselineFrames1Fps']}（视觉 Token 节省 {sav['tokenSavedPercent']}%）"
        )
        print(f"消除垃圾片段：{sav['junkRemovedSec']}s（{sav['junkRemovedPercent']}%）")
        print(f"报告：{Path(manifest['outputDir']) / 'summary.md'}")


if __name__ == "__main__":
    main()
