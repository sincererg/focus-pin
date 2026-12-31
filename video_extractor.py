"""focus-pin v3 视频关键帧智能抽取引擎（CLI + 可复用模块）。

借鉴 GitHub 经典开源方案的核心思路：
1. PySceneDetect ContentDetector：自适应间隔采样 + 全局/分块场景变化检测
2. FFmpeg scene filter：基于 select='gt(scene,THRESHOLD)' 与 showinfo 提取精确 pts_time
3. lecture-to-notes / course2md：板书讲题「防遮挡稳定检测 + 增量笔迹增长检测」，
   跳过老师转身走动遮挡画面的瞬间，保留每一步新写的公式与圈画
4. slides-extractor：64 位 dHash 感知差异哈希 + 汉明距离去重，过滤静态冗余帧
5. BiliNote / video2doc：支持 `--srt` 字幕对齐或 `--asr` 语音转写，输出带语音上下文的讲义
"""

import argparse
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from audio_asr import align_transcript_to_frames, parse_srt_or_vtt, transcribe_video
from demo_data import get_demo_lecture_data
from llm_client import analyze_image


def detect_video_engines() -> Dict[str, bool]:
    """探测当前环境可用的视频关键帧抽取引擎。"""
    return {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "opencv": importlib.util.find_spec("cv2") is not None,
        "browserNative": True,
    }


def format_timestamp(seconds: float) -> str:
    """将秒数格式化为 MM:SS（超过 1 小时自动转为 HH:MM:SS）。"""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def compute_dhash_from_gray(grid_9x8: List[List[float]]) -> int:
    """根据 9 列 × 8 行灰度值矩阵计算 64-bit 感知差异哈希（dHash）。"""
    if len(grid_9x8) != 8 or any(len(row) != 9 for row in grid_9x8):
        raise ValueError("dHash 输入矩阵必须为 8 行 × 9 列灰度值。")
    bits = 0
    for row in grid_9x8:
        for col in range(8):
            bits = (bits << 1) | (1 if row[col + 1] > row[col] else 0)
    return bits


def hamming_distance(hash_a: int, hash_b: int) -> int:
    """计算两个 64-bit 感知哈希之间的汉明距离（不同比特位数量）。"""
    return (hash_a ^ hash_b).bit_count()


def _load_dotenv_if_present(env_path: Path) -> None:
    """轻量加载 .env（仅在 CLI --analyze / --asr 模式下使用，不覆盖已有环境变量）。"""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _probe_duration_ffprobe(video_path: Path) -> float:
    """尝试使用 ffprobe 获取视频总时长（秒）；不可用时返回 0。"""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0
    cmd = [
        ffprobe,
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


def _assign_time_ranges(frames: List[Dict[str, Any]], duration: float) -> List[Dict[str, Any]]:
    """为每帧补充 [startSec, endSec] 时间区间，便于与语音逐字稿精准对齐。"""
    ordered = sorted(frames, key=lambda x: float(x.get("timestamp", 0.0)))
    for i, item in enumerate(ordered):
        ts = float(item.get("timestamp", 0.0))
        if i == 0:
            item["startSec"] = 0.0
        else:
            prev_ts = float(ordered[i - 1].get("timestamp", 0.0))
            item["startSec"] = round((prev_ts + ts) / 2.0, 2)
        if i < len(ordered) - 1:
            next_ts = float(ordered[i + 1].get("timestamp", ts))
            item["endSec"] = round((ts + next_ts) / 2.0, 2)
        else:
            item["endSec"] = round(max(duration, ts), 2)
    return ordered


def _select_top_frames_by_time(
    candidates: List[Dict[str, Any]],
    max_frames: int,
) -> List[Dict[str, Any]]:
    """当候选帧过多时，保留首帧并按变化强度精选，最后按时间升序返回。"""
    if len(candidates) <= max_frames:
        return sorted(candidates, key=lambda x: x["timestamp"])

    first = candidates[0]
    rest = sorted(
        candidates[1:],
        key=lambda x: x.get("sceneScore", 0.0),
        reverse=True,
    )
    selected = [first] + rest[: max(0, max_frames - 1)]
    return sorted(selected, key=lambda x: x["timestamp"])


def extract_with_ffmpeg(
    video_path: Path,
    out_dir: Path,
    threshold: float = 0.20,
    max_frames: int = 8,
    sample_fps: float = 1.0,
) -> Tuple[List[Dict[str, Any]], float]:
    """使用 FFmpeg scene 过滤器 + showinfo 提取场景切换关键帧。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = out_dir / "_ffmpeg_raw"
    if raw_dir.exists():
        shutil.rmtree(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)

    pattern = str(raw_dir / "raw_%04d.png")
    vf_expr = (
        f"fps={sample_fps:.3f},"
        f"select='eq(n,0)+gt(scene,{threshold:.3f})',"
        "scale='min(1280,iw)':-2,"
        "showinfo"
    )
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        vf_expr,
        "-vsync",
        "vfr",
        pattern,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg 抽帧失败：{proc.stderr[-300:] if proc.stderr else '未知错误'}")

    pts_list = [float(m.group(1)) for m in re.finditer(r"pts_time:([0-9.]+)", proc.stderr or "")]
    raw_files = sorted(raw_dir.glob("raw_*.png"))
    duration = _probe_duration_ffprobe(video_path)

    # 场景切换过少（如连续板书视频）时，自动改用均匀时间点补采
    if len(raw_files) < min(4, max_frames) and duration > 2.0:
        shutil.rmtree(raw_dir)
        raw_dir.mkdir(parents=True, exist_ok=True)
        target_count = max(4, min(max_frames, 6))
        step = duration / target_count
        even_fps = 1.0 / max(step, 0.5)
        even_cmd = [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            f"fps={even_fps:.4f},scale='min(1280,iw)':-2,showinfo",
            "-frames:v",
            str(target_count),
            pattern,
        ]
        even_proc = subprocess.run(even_cmd, capture_output=True, text=True, check=False)
        pts_list = [
            float(m.group(1))
            for m in re.finditer(r"pts_time:([0-9.]+)", even_proc.stderr or "")
        ]
        raw_files = sorted(raw_dir.glob("raw_*.png"))

    candidates: List[Dict[str, Any]] = []
    for idx, img_path in enumerate(raw_files):
        ts = pts_list[idx] if idx < len(pts_list) else float(idx)
        score = 1.0 if idx == 0 else round(min(1.0, max(threshold, 0.35)), 4)
        candidates.append({"rawPath": img_path, "timestamp": ts, "sceneScore": score})

    selected = _select_top_frames_by_time(candidates, max_frames)
    frames: List[Dict[str, Any]] = []
    for idx, item in enumerate(selected, start=1):
        ts = round(float(item["timestamp"]), 2)
        ts_label = format_timestamp(ts)
        safe_ts = ts_label.replace(":", "-")
        final_name = f"frame_{idx:02d}_{safe_ts}.png"
        final_path = out_dir / final_name
        shutil.move(str(item["rawPath"]), str(final_path))
        frames.append(
            {
                "id": idx,
                "timestamp": ts,
                "timestampLabel": ts_label,
                "sceneScore": item["sceneScore"],
                "imagePath": str(final_path),
                "fileName": final_name,
            }
        )

    shutil.rmtree(raw_dir, ignore_errors=True)
    if duration <= 0 and frames:
        duration = frames[-1]["timestamp"]
    return _assign_time_ranges(frames, duration), round(duration, 2)


def _opencv_gray_9x8(cv2_mod: Any, frame_bgr: Any) -> List[List[float]]:
    gray = cv2_mod.cvtColor(frame_bgr, cv2_mod.COLOR_BGR2GRAY)
    small = cv2_mod.resize(gray, (9, 8), interpolation=cv2_mod.INTER_AREA)
    return [[float(small[r, c]) for c in range(9)] for r in range(8)]


def _opencv_scene_score(cv2_mod: Any, prev_small: Any, curr_small: Any) -> float:
    """融合全局平均亮度差与 4×3 网格最大局部变化分。"""
    diff = cv2_mod.absdiff(prev_small, curr_small) / 255.0
    global_diff = float(diff.mean())
    h, w = diff.shape
    rows, cols = 3, 4
    bh, bw = max(1, h // rows), max(1, w // cols)
    max_block = 0.0
    for r in range(rows):
        for c in range(cols):
            block = diff[r * bh : (r + 1) * bh, c * bw : (c + 1) * bw]
            val = float(block.mean())
            if val > max_block:
                max_block = val
    return round(0.55 * global_diff + 0.45 * max_block, 4)


def _opencv_stroke_gain(cv2_mod: Any, ref_small: Any, curr_small: Any) -> float:
    """板书增量检测：计算相较上一保留板书帧新增高对比笔迹的像素占比。"""
    diff = cv2_mod.absdiff(ref_small, curr_small)
    changed_ratio = float((diff > 28).mean())
    return round(min(1.0, changed_ratio * 4.5), 4)


def _save_opencv_frame(cv2_mod: Any, frame_bgr: Any, out_path: Path) -> None:
    h, w = frame_bgr.shape[:2]
    max_dim = 1280
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        frame_bgr = cv2_mod.resize(
            frame_bgr,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2_mod.INTER_AREA,
        )
    ok, buf = cv2_mod.imencode(".png", frame_bgr)
    if not ok:
        raise RuntimeError("OpenCV PNG 编码失败。")
    out_path.write_bytes(buf.tobytes())


def extract_with_opencv(
    video_path: Path,
    out_dir: Path,
    mode: str = "blackboard",
    threshold: float = 0.18,
    max_frames: int = 8,
    min_gap_sec: float = 2.0,
    dedup_distance: int = 6,
) -> Tuple[List[Dict[str, Any]], float]:
    """使用 OpenCV 自适应采样。

    - blackboard 模式：防老师遮挡稳定性过滤 + 新增板书笔迹检测 + dHash 去重
    - slides 模式：全局 + 4×3 局部块场景变化检测 + dHash 去重
    """
    import cv2  # 按需导入

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV 无法打开视频文件：{video_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = total_frames / fps if (fps > 0 and total_frames > 0) else 0.0
    target_samples = 110 if mode == "blackboard" else 90
    step_sec = max(0.5, duration / target_samples) if duration > 0 else 1.0
    step_frames = max(1, int(round(step_sec * fps)))
    probe_offset = max(1, int(round(0.35 * fps)))

    candidates: List[Dict[str, Any]] = []
    seen_hashes: List[int] = []
    prev_small = None
    last_kept_small = None
    last_keep_ts = -1e9
    frame_idx = 0

    try:
        while True:
            if total_frames > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok:
                break

            ts = frame_idx / fps if fps > 0 else float(len(candidates))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            curr_small = cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA)

            if last_kept_small is None:
                dhash = compute_dhash_from_gray(_opencv_gray_9x8(cv2, frame))
                candidates.append(
                    {"timestamp": ts, "sceneScore": 1.0, "dhash": dhash, "frame": frame.copy()}
                )
                seen_hashes.append(dhash)
                last_kept_small = curr_small
                last_keep_ts = ts
            else:
                if mode == "blackboard":
                    # 瞬时运动探测：若老师正大幅转身/走过黑板，跳过此不稳定帧
                    is_stable = True
                    if total_frames <= 0 or (frame_idx + probe_offset) < total_frames:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx + probe_offset)
                        ok2, next_frame = cap.read()
                        if ok2:
                            next_small = cv2.resize(
                                cv2.cvtColor(next_frame, cv2.COLOR_BGR2GRAY),
                                (64, 36),
                                interpolation=cv2.INTER_AREA,
                            )
                            motion = float((cv2.absdiff(curr_small, next_small) / 255.0).mean())
                            if motion > 0.085:
                                is_stable = False

                    score = _opencv_stroke_gain(cv2, last_kept_small, curr_small)
                    should_keep = is_stable and score >= threshold and (ts - last_keep_ts) >= min_gap_sec
                else:
                    score = _opencv_scene_score(cv2, prev_small, curr_small) if prev_small is not None else 0.0
                    should_keep = score >= threshold and (ts - last_keep_ts) >= min_gap_sec

                if should_keep:
                    dhash = compute_dhash_from_gray(_opencv_gray_9x8(cv2, frame))
                    min_dist = 2 if mode == "blackboard" else dedup_distance
                    is_dup = any(hamming_distance(dhash, h) <= min_dist for h in seen_hashes)
                    if not is_dup or (mode == "blackboard" and score >= threshold * 1.35):
                        candidates.append(
                            {
                                "timestamp": ts,
                                "sceneScore": score,
                                "dhash": dhash,
                                "frame": frame.copy(),
                            }
                        )
                        seen_hashes.append(dhash)
                        last_kept_small = curr_small
                        last_keep_ts = ts

            prev_small = curr_small
            frame_idx += step_frames
            if total_frames > 0 and frame_idx >= total_frames:
                break
    finally:
        cap.release()

    if not candidates:
        raise RuntimeError("未能从视频中读取到有效画面帧。")

    selected = _select_top_frames_by_time(candidates, max_frames)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames: List[Dict[str, Any]] = []
    for idx, item in enumerate(selected, start=1):
        ts = round(float(item["timestamp"]), 2)
        ts_label = format_timestamp(ts)
        safe_ts = ts_label.replace(":", "-")
        final_name = f"frame_{idx:02d}_{safe_ts}.png"
        final_path = out_dir / final_name
        _save_opencv_frame(cv2, item["frame"], final_path)
        frames.append(
            {
                "id": idx,
                "timestamp": ts,
                "timestampLabel": ts_label,
                "sceneScore": item["sceneScore"],
                "imagePath": str(final_path),
                "fileName": final_name,
            }
        )

    if duration <= 0 and frames:
        duration = frames[-1]["timestamp"]
    return _assign_time_ranges(frames, duration), round(duration, 2)


def build_video_markdown(manifest: Dict[str, Any]) -> str:
    """将多帧关键帧与三模态注意点汇总为带时间戳的结构化 Markdown 讲义。"""
    title = manifest.get("videoName") or "视频关键帧讲义"
    frames = manifest.get("frames") or []
    points = manifest.get("attentionPoints") or []
    lines = [
        f"# {title}",
        "",
        (
            f"> 引擎：`{manifest.get('engine', 'unknown')}` ｜ "
            f"关键帧：{len(frames)} 张 ｜ "
            f"时长：{format_timestamp(float(manifest.get('duration', 0)))}"
        ),
        "",
    ]

    if points:
        kind_labels = {"problem": "题目", "step": "步骤", "mark": "圈画", "speech": "口诀"}
        lines.append("## 渐进注意点与旁侧讲义")
        lines.append("")
        for p in points:
            tag = kind_labels.get(p.get("kind", "step"), "重点")
            lines.append(f"### [{p.get('timestamp', '00:00')}] ({tag}) {p.get('title', '重点')}")
            if p.get("boardText"):
                lines.append(f"- **板书内容**：`{p['boardText']}`")
            if p.get("drawnMark"):
                lines.append(f"- **圈画标记**：{p['drawnMark']}")
            if p.get("speechNote"):
                lines.append(f"- **老师口述**：{p['speechNote']}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    for frame in frames:
        ts_label = frame.get("timestampLabel") or format_timestamp(float(frame.get("timestamp", 0)))
        lines.append(f"## [{ts_label}] 关键帧 #{frame.get('id', '')}")
        if frame.get("fileName"):
            lines.append(f"- 画面文件：`{frame['fileName']}`")
        if frame.get("speechSegment"):
            lines.append(f"- **本段口述**：{frame['speechSegment']}")
        items = frame.get("items") or []
        if items:
            for item in items:
                lines.append(
                    f"{item.get('id', '-')}. **{item.get('title', '重点')}**：{item.get('summary', '')}"
                )
        else:
            lines.append("- *尚未执行视觉注意力标注，可加 `--analyze` 或在网页中一键分析。*")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _write_outputs(out_dir: Path, manifest: Dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(build_video_markdown(manifest), encoding="utf-8")


def extract_keyframes(
    video_path: str,
    out_dir: str = "keyframes",
    engine: str = "auto",
    mode: str = "blackboard",
    max_frames: int = 8,
    threshold: float = 0.18,
    min_gap_sec: float = 2.0,
    dedup_distance: int = 6,
    srt_path: Optional[str] = None,
    use_asr: bool = False,
    analyze: bool = False,
) -> Dict[str, Any]:
    """统一抽帧入口：支持板书防遮挡增量抽帧、字幕对齐/ASR 与视觉标注。"""
    src = Path(video_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"找不到视频文件：{src}")

    _load_dotenv_if_present(Path(__file__).resolve().parent / ".env")
    engines = detect_video_engines()
    chosen = engine.strip().lower()
    if chosen == "auto":
        if engines["opencv"] and mode == "blackboard":
            chosen = "opencv"
        elif engines["ffmpeg"]:
            chosen = "ffmpeg"
        elif engines["opencv"]:
            chosen = "opencv"
        else:
            raise RuntimeError(
                "未检测到本地视频抽帧引擎（FFmpeg 或 OpenCV）。\n"
                "可选方案：\n"
                "1. 安装 OpenCV（支持板书增量检测）：pip install -r requirements-video.txt\n"
                "2. 或安装 FFmpeg：winget install Gyan.FFmpeg\n"
                "3. 或运行 py server.py，直接使用网页端【零依赖浏览器板书抽帧】！"
            )
    elif chosen == "ffmpeg" and not engines["ffmpeg"]:
        raise RuntimeError("当前系统未安装 FFmpeg，请安装后重试或改用 --engine auto。")
    elif chosen == "opencv" and not engines["opencv"]:
        raise RuntimeError("当前 Python 环境未安装 OpenCV，请运行 pip install -r requirements-video.txt。")

    target_dir = Path(out_dir).expanduser().resolve()
    if chosen == "ffmpeg":
        frames, duration = extract_with_ffmpeg(
            src, target_dir, threshold=threshold, max_frames=max_frames
        )
    else:
        frames, duration = extract_with_opencv(
            src,
            target_dir,
            mode=mode,
            threshold=threshold,
            max_frames=max_frames,
            min_gap_sec=min_gap_sec,
            dedup_distance=dedup_distance,
        )

    transcript_text = ""
    if srt_path:
        sub_file = Path(srt_path).expanduser().resolve()
        if not sub_file.is_file():
            raise FileNotFoundError(f"找不到字幕文件：{sub_file}")
        raw_sub = sub_file.read_text(encoding="utf-8", errors="ignore")
        segments = parse_srt_or_vtt(raw_sub)
        frames = align_transcript_to_frames(segments, frames, duration=duration)
        transcript_text = raw_sub
    elif use_asr:
        asr_res = transcribe_video(str(src))
        frames = align_transcript_to_frames(asr_res["segments"], frames, duration=duration)
        transcript_text = asr_res["transcript"]

    if analyze:
        for frame in frames:
            img_b64 = base64.b64encode(Path(frame["imagePath"]).read_bytes()).decode("ascii")
            res = analyze_image(
                image_b64=img_b64,
                mime_type="image/png",
                is_demo_image=False,
                frame_timestamp=frame["timestampLabel"],
            )
            frame["items"] = res.get("items", [])
            frame["mode"] = res.get("mode", "demo")

    manifest: Dict[str, Any] = {
        "videoName": src.name,
        "videoPath": str(src),
        "engine": chosen,
        "mode": mode,
        "duration": duration,
        "frameCount": len(frames),
        "outputDir": str(target_dir),
        "transcript": transcript_text,
        "frames": frames,
    }
    _write_outputs(target_dir, manifest)
    return manifest


def run_demo_manifest(out_dir: str = "keyframes") -> Dict[str, Any]:
    """无需视频文件，生成 v3 板书讲题示例 manifest.json 与 summary.md。"""
    target_dir = Path(out_dir).expanduser().resolve()
    base_web_dir = Path(__file__).resolve().parent / "web"
    manifest = get_demo_lecture_data()
    manifest["outputDir"] = str(target_dir)
    manifest["frameCount"] = len(manifest["frames"])
    for frame in manifest["frames"]:
        frame["imagePath"] = str(base_web_dir / frame["fileName"])
    _write_outputs(target_dir, manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="focus-pin v3 视频关键帧智能抽取工具（板书防遮挡增量 / PPT 切换 / 语音对齐）"
    )
    parser.add_argument("video", nargs="?", help="本地视频文件路径（如 lecture.mp4）")
    parser.add_argument("--out", default="keyframes", help="关键帧输出目录（默认 keyframes）")
    parser.add_argument(
        "--engine",
        choices=["auto", "ffmpeg", "opencv"],
        default="auto",
        help="抽帧引擎：auto / ffmpeg / opencv",
    )
    parser.add_argument(
        "--mode",
        choices=["blackboard", "slides"],
        default="blackboard",
        help="抽帧模式：blackboard（板书防遮挡增量，默认）/ slides（PPT 翻页）",
    )
    parser.add_argument("--max-frames", type=int, default=8, help="最多保留的关键帧数量（默认 8）")
    parser.add_argument("--threshold", type=float, default=0.18, help="变化阈值 0~1（默认 0.18）")
    parser.add_argument("--min-gap", type=float, default=2.0, help="相邻关键帧最小间隔秒数（默认 2.0）")
    parser.add_argument("--dedup-distance", type=int, default=6, help="dHash 去重汉明距离阈值（默认 6）")
    parser.add_argument("--srt", default=None, help="可选字幕文件路径（.srt / .vtt / 时间戳文本）")
    parser.add_argument("--asr", action="store_true", help="自动调用本地/云端 Whisper 转写语音并按帧对齐")
    parser.add_argument("--analyze", action="store_true", help="抽帧后同步调用视觉模型标注关键信息")
    parser.add_argument("--demo", action="store_true", help="生成 v3 板书讲题示例 manifest.json 和 summary.md")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出清单（方便 AI 插件调用）")
    args = parser.parse_args()

    try:
        if args.demo:
            manifest = run_demo_manifest(out_dir=args.out)
        elif args.video:
            manifest = extract_keyframes(
                video_path=args.video,
                out_dir=args.out,
                engine=args.engine,
                mode=args.mode,
                max_frames=max(1, args.max_frames),
                threshold=max(0.02, min(0.95, args.threshold)),
                min_gap_sec=max(0.2, args.min_gap),
                dedup_distance=max(0, args.dedup_distance),
                srt_path=args.srt,
                use_asr=args.asr,
                analyze=args.analyze,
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
        print(f"已完成关键帧抽取：共 {manifest['frameCount']} 帧（引擎：{manifest['engine']}）")
        print(f"清单文件：{Path(manifest['outputDir']) / 'manifest.json'}")
        print(f"讲义汇总：{Path(manifest['outputDir']) / 'summary.md'}")


if __name__ == "__main__":
    main()
