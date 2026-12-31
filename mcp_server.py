"""focus-pin v3.1 标准 Model Context Protocol (MCP) 服务端。

特点：
- 纯 Python 3 标准库实现，零第三方依赖（无需 pip install mcp）
- 双传输协议支持：
  1. --transport stdio（默认）：适配 Antigravity、Claude Code、Claude Desktop、
     OpenAI Codex、Cursor、Windsurf、Cline 等本地桌面/CLI 智能体
  2. --transport http --host 127.0.0.1 --port 8765：适配 ChatGPT Connectors 等远程 HTTP MCP 客户端

注意：stdio 模式下严禁向 stdout 打印任何非 JSON-RPC 日志，所有日志仅输出到 stderr。
"""

import argparse
import base64
import importlib.util
import json
import mimetypes
import os
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from attention_trigger import run_attention_prefilter, run_demo_prefilter
from audio_asr import align_transcript_to_frames, detect_asr_engines, parse_srt_or_vtt
from llm_client import analyze_image, resolve_runtime_config
from video_extractor import (
    detect_video_engines,
    extract_keyframes,
    run_demo_manifest,
)

SERVER_NAME = "focus-pin"
SERVER_VERSION = "3.2.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

KIND_LABELS = {
    "problem": "题目/结构",
    "step": "步骤/操作",
    "mark": "圈画/关键位",
    "speech": "口述/口诀",
}


def _load_dotenv(env_path: Path) -> None:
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


def _log(msg: str) -> None:
    print(f"[focus-pin-mcp] {msg}", file=sys.stderr, flush=True)


def _find_ffmpeg_bin() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return str(Path(found).parent)
    # 兼容 Windows WinGet 安装后当前 GUI 进程 PATH 尚未刷新的场景
    local_app = os.getenv("LOCALAPPDATA")
    if local_app:
        pkg_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if pkg_root.is_dir():
            for exe in pkg_root.glob("Gyan.FFmpeg*/**/ffmpeg.exe"):
                return str(exe.parent)
    return None


def _find_node_bin() -> Optional[str]:
    found = shutil.which("node")
    if found:
        return found
    for candidate in (Path(r"D:\node.exe"), Path(r"C:\Program Files\nodejs\node.exe")):
        if candidate.is_file():
            return str(candidate)
    return None


# ---------------- MCP Tools 定义 ----------------
TOOLS: List[Dict[str, Any]] = [
    {
        "name": "focus_pin_status",
        "description": "检查 focus-pin 当前运行状态：视觉模型 API Key、视频抽帧引擎（FFmpeg/OpenCV）、语音引擎（Whisper/API）与 yt-dlp 可用性。",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "focus_pin_attention_prefilter",
        "description": "【省 Token 首选】在本地执行零 LLM Token 多模态注意力预筛选（视觉突变 + 声学语调/音量/停顿 + 关键词 + 时间轴 NMS 去重），消除静音静止垃圾时间并只导出少量高价值关键帧，附带 Token 节省比例报告。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "videoPath": {"type": "string", "description": "本地视频文件路径"},
                "outDir": {"type": "string", "description": "输出目录，默认 keyframes"},
                "maxFrames": {"type": "integer", "description": "最多保留高价值帧数，默认 8"},
                "minGapSec": {"type": "integer", "description": "NMS 最小时间间隔秒数，默认 12"},
                "srtPath": {"type": "string", "description": "可选字幕文件路径（命中关键词加权）"},
                "keywords": {
                    "type": "array",
                    "description": "可选自定义关键词列表",
                    "items": {"type": "string"},
                },
                "demo": {"type": "boolean", "description": "设为 true 可免视频演示预筛选报告"},
            },
        },
    },
    {
        "name": "focus_pin_extract_keyframes",
        "description": "从本地教学/实盘视频中执行防遮挡板书增量抽帧或 PPT 翻页抽帧（含 dHash 去重），输出关键帧清单与 summary.md。传 demo=true 可免视频体验示例输出。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "videoPath": {"type": "string", "description": "本地视频文件绝对或相对路径"},
                "outDir": {"type": "string", "description": "关键帧输出目录，默认 keyframes"},
                "mode": {
                    "type": "string",
                    "enum": ["blackboard", "slides"],
                    "description": "抽帧模式：blackboard（板书防遮挡增量，默认）或 slides（PPT 翻页）",
                },
                "maxFrames": {"type": "integer", "description": "最多保留关键帧数量，默认 8"},
                "threshold": {"type": "number", "description": "变化灵敏度阈值 0~1，默认 0.18"},
                "srtPath": {"type": "string", "description": "可选字幕文件路径（.srt / .vtt / 时间戳文本）"},
                "useAsr": {"type": "boolean", "description": "是否调用本地/云端 Whisper 自动转写语音"},
                "analyze": {"type": "boolean", "description": "是否同步调用视觉模型标注关键区域"},
                "demo": {"type": "boolean", "description": "设为 true 时不读取真实视频，直接返回内置板书讲题示例清单"},
            },
        },
    },
    {
        "name": "focus_pin_analyze_image",
        "description": "对单张本地图片或 Base64 截图执行视觉注意力定位，返回 3–5 个归一化 [x1, y1, x2, y2] 关键区域与简短总结。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "imagePath": {"type": "string", "description": "本地图片路径（与 imageBase64 二选一）"},
                "imageBase64": {"type": "string", "description": "图片 Base64 数据（可带 data:image/... 前缀）"},
                "mimeType": {"type": "string", "description": "图片 MIME 类型，默认 image/png"},
                "frameTimestamp": {"type": "string", "description": "可选：若来自视频帧，传入时间戳如 01:42"},
            },
        },
    },
    {
        "name": "focus_pin_parse_subtitles",
        "description": "解析 .srt / .vtt 字幕或 `[00:12] 文本` 格式逐字稿，并按每帧时间区间 [startSec, endSec] 对齐挂载到 frames。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subtitleText": {"type": "string", "description": "字幕或逐字稿原始文本"},
                "frames": {
                    "type": "array",
                    "description": "可选关键帧数组（每项含 id、timestamp 或 startSec/endSec）",
                    "items": {"type": "object"},
                },
            },
            "required": ["subtitleText"],
        },
    },
    {
        "name": "focus_pin_download_video",
        "description": "调用本机 yt-dlp 与 FFmpeg 下载公开在线视频及中英字幕至 downloads/。若平台触发登录/反机器人验证会如实报错停止，绝不绕过验证。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "在线视频 URL（如 YouTube / B站）"},
                "outDir": {"type": "string", "description": "下载保存目录，默认 downloads"},
                "maxHeight": {"type": "integer", "description": "最大视频高度分辨率，默认 720"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "focus_pin_generate_handout",
        "description": "将四类渐进注意点（problem / step / mark / speech）汇编成结构化 Markdown 复习讲义，可选写入本地文件。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "讲义标题"},
                "source": {"type": "string", "description": "可选来源文件名或 URL"},
                "attentionPoints": {
                    "type": "array",
                    "description": "注意点列表，每项含 timestamp、kind、title、boardText、drawnMark、speechNote",
                    "items": {"type": "object"},
                },
                "outputPath": {"type": "string", "description": "可选：将生成的 Markdown 写入该本地路径"},
            },
            "required": ["title", "attentionPoints"],
        },
    },
]

# ---------------- MCP Prompts 定义 ----------------
PROMPTS: List[Dict[str, Any]] = [
    {
        "name": "analyze_video_lecture",
        "description": "分析单个板书讲题或实盘视频：抽帧 + 字幕对齐 + 拆解题目/步骤/圈画/口诀四类注意点并生成讲义。",
        "arguments": [
            {"name": "target", "description": "本地视频路径或在线视频 URL", "required": True},
        ],
    },
    {
        "name": "summarize_multi_video_patterns",
        "description": "批量分析多个视频或链接，先分篇整理再汇总一份「跨视频统一规律与方法论总文档」。",
        "arguments": [
            {"name": "targets", "description": "逗号分隔的多个视频路径或 URL", "required": True},
        ],
    },
]


def _tool_status() -> Tuple[Dict[str, Any], bool]:
    cfg = resolve_runtime_config()
    return {
        "version": SERVER_VERSION,
        "mode": cfg["mode"],
        "provider": cfg["provider"],
        "model": cfg["model"],
        "hasApiKey": cfg["has_api_key"],
        "videoEngines": detect_video_engines(),
        "asrEngines": detect_asr_engines(),
        "ytDlpInstalled": importlib.util.find_spec("yt_dlp") is not None,
        "ffmpegBin": _find_ffmpeg_bin(),
        "nodeBin": _find_node_bin(),
    }, False


def _tool_extract_keyframes(args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    out_dir = str(args.get("outDir") or (BASE_DIR / "keyframes"))
    if args.get("demo"):
        return run_demo_manifest(out_dir=out_dir), False

    video_path = str(args.get("videoPath") or "").strip()
    if not video_path:
        return {"error": "请提供 videoPath，或传 demo=true 体验内置示例。"}, True

    manifest = extract_keyframes(
        video_path=video_path,
        out_dir=out_dir,
        mode=str(args.get("mode") or "blackboard"),
        max_frames=max(1, int(args.get("maxFrames") or 8)),
        threshold=max(0.02, min(0.95, float(args.get("threshold") or 0.18))),
        srt_path=str(args["srtPath"]).strip() if args.get("srtPath") else None,
        use_asr=bool(args.get("useAsr", False)),
        analyze=bool(args.get("analyze", False)),
    )
    return manifest, False


def _tool_analyze_image(args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    image_path = str(args.get("imagePath") or "").strip()
    image_b64 = str(args.get("imageBase64") or "").strip()
    mime_type = str(args.get("mimeType") or "image/png").strip() or "image/png"
    frame_ts = str(args["frameTimestamp"]).strip() if args.get("frameTimestamp") else None

    if image_path:
        p = Path(image_path).expanduser().resolve()
        if not p.is_file():
            return {"error": f"找不到图片文件：{p}"}, True
        image_b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        mime_type = mimetypes.guess_type(str(p))[0] or mime_type
    elif image_b64.startswith("data:") and "," in image_b64:
        header, image_b64 = image_b64.split(",", 1)
        if ";" in header:
            mime_type = header[5:].split(";", 1)[0] or mime_type

    if not image_b64:
        return {"error": "请提供 imagePath 或 imageBase64。"}, True

    return analyze_image(
        image_b64=image_b64,
        mime_type=mime_type,
        is_demo_image=False,
        frame_timestamp=frame_ts,
    ), False


def _tool_parse_subtitles(args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    subtitle_text = str(args.get("subtitleText") or "")
    frames = args.get("frames") or []
    segments = parse_srt_or_vtt(subtitle_text)
    aligned = align_transcript_to_frames(segments, frames) if frames else []
    return {
        "segmentCount": len(segments),
        "segments": segments,
        "frames": aligned,
    }, False


def _tool_download_video(args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    url = str(args.get("url") or "").strip()
    if not url:
        return {"error": "请提供视频链接 url。"}, True
    if importlib.util.find_spec("yt_dlp") is None:
        return {
            "error": "当前 Python 环境未安装 yt-dlp，请运行：python -m pip install -U yt-dlp"
        }, True

    out_dir = Path(str(args.get("outDir") or (BASE_DIR / "downloads"))).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    max_height = max(240, int(args.get("maxHeight") or 720))

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--remote-components",
        "ejs:github",
        "--write-subs",
        "--write-auto-subs",
        "--sub-lang",
        "zh-Hans,zh-Hant,en",
        "--convert-subs",
        "srt",
        "-f",
        f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "--merge-output-format",
        "mp4",
        "--print",
        "after_move:filepath",
        "-o",
        str(out_dir / "%(title)s [%(id)s].%(ext)s"),
        url,
    ]
    ffmpeg_bin = _find_ffmpeg_bin()
    if ffmpeg_bin:
        cmd.extend(["--ffmpeg-location", ffmpeg_bin])
    node_bin = _find_node_bin()
    if node_bin:
        cmd.extend(["--js-runtimes", f"node:{node_bin}"])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=240)
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or "下载失败").strip()[-600:]
        return {"error": f"yt-dlp 下载失败：{err_tail}"}, True

    paths = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip() and Path(ln.strip()).is_file()]
    return {
        "url": url,
        "outputDir": str(out_dir),
        "downloadedFiles": paths,
    }, False


def _tool_generate_handout(args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    title = str(args.get("title") or "Focus-Pin 讲义").strip()
    source = str(args.get("source") or "").strip()
    points = args.get("attentionPoints") or []
    if not isinstance(points, list) or not points:
        return {"error": "attentionPoints 必须为非空数组。"}, True

    lines = [f"# {title}", ""]
    meta = [f"共 {len(points)} 个渐进注意点"]
    if source:
        meta.append(f"来源：{source}")
    lines.append(f"> {' ｜ '.join(meta)}（由 focus-pin MCP 生成）")
    lines.append("")

    groups = [
        ("一、题目与背景结构", [p for p in points if p.get("kind") == "problem"]),
        ("二、逐步板书与关键操作", [p for p in points if p.get("kind", "step") == "step"]),
        ("三、圈画重点与口述口诀", [p for p in points if p.get("kind") in ("mark", "speech")]),
    ]
    for heading, items in groups:
        if not items:
            continue
        lines.append(f"## {heading}")
        lines.append("")
        for p in items:
            ts = f"`[{p['timestamp']}]` " if p.get("timestamp") else ""
            tag = KIND_LABELS.get(str(p.get("kind", "step")), "重点")
            lines.append(f"### {ts}({tag}) {p.get('title', '重点')}")
            if p.get("boardText"):
                lines.append(f"- **画面/板书**：`{p['boardText']}`")
            if p.get("drawnMark"):
                lines.append(f"- **圈画/标记**：{p['drawnMark']}")
            if p.get("speechNote"):
                lines.append(f"- **口述/口诀**：{p['speechNote']}")
            lines.append("")

    markdown = "\n".join(lines).rstrip() + "\n"
    saved_path = None
    if args.get("outputPath"):
        out = Path(str(args["outputPath"])).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        saved_path = str(out)
    return {"markdown": markdown, "savedPath": saved_path}, False


def _tool_attention_prefilter(args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    out_dir = str(args.get("outDir") or (BASE_DIR / "keyframes"))
    if args.get("demo"):
        return run_demo_prefilter(out_dir=out_dir), False
    video_path = str(args.get("videoPath") or "").strip()
    if not video_path:
        return {"error": "请提供 videoPath，或传 demo=true 体验预筛选示例。"}, True
    kws = args.get("keywords")
    if isinstance(kws, str):
        kws = [k.strip() for k in kws.split(",") if k.strip()]
    return run_attention_prefilter(
        video_path=video_path,
        out_dir=out_dir,
        max_frames=max(1, int(args.get("maxFrames") or 8)),
        min_gap_sec=max(3, int(args.get("minGapSec") or 12)),
        srt_path=str(args["srtPath"]).strip() if args.get("srtPath") else None,
        keywords=kws if isinstance(kws, list) else None,
    ), False


TOOL_HANDLERS = {
    "focus_pin_status": lambda _args: _tool_status(),
    "focus_pin_attention_prefilter": _tool_attention_prefilter,
    "focus_pin_extract_keyframes": _tool_extract_keyframes,
    "focus_pin_analyze_image": _tool_analyze_image,
    "focus_pin_parse_subtitles": _tool_parse_subtitles,
    "focus_pin_download_video": _tool_download_video,
    "focus_pin_generate_handout": _tool_generate_handout,
}


def _handle_jsonrpc(req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    # 无 id 的通知消息（如 notifications/initialized）不需要返回响应
    if req_id is None:
        return None

    try:
        if method == "initialize":
            client_proto = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": client_proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "prompts": {"listChanged": False},
                    },
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            handler = TOOL_HANDLERS.get(tool_name)
            if handler is None:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"未知工具：{tool_name}"},
                }
            payload, is_error = handler(tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}
                    ],
                    "isError": is_error,
                },
            }

        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": PROMPTS}}

        if method == "prompts/get":
            pname = params.get("name")
            pargs = params.get("arguments") or {}
            if pname == "analyze_video_lecture":
                target = pargs.get("target", "<视频路径或链接>")
                text = (
                    f"请使用 focus-pin MCP 工具分析视频：{target}。\n"
                    "1. 若为在线链接先调用 focus_pin_download_video 下载视频与字幕；\n"
                    "2. 【省 Token 第一步】优先调用 focus_pin_attention_prefilter 本地零 Token 预筛选，滤除垃圾片段，只读取筛选出的高价值关键帧；\n"
                    "3. 拆解 problem/step/mark/speech 四类渐进注意点；\n"
                    "4. 调用 focus_pin_generate_handout 生成结构化讲义并汇报节省的 Token 比例。"
                )
            elif pname == "summarize_multi_video_patterns":
                targets = pargs.get("targets", "<多个视频路径或链接>")
                text = (
                    f"请依次分析以下多个视频：{targets}。\n"
                    "先逐个视频调用 focus-pin 工具输出分篇讲义，"
                    "最后额外汇总一份「跨视频统一规律与方法论总文档」（含对比表、共性 SOP 与易错/风险清单）。"
                )
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"未知提示模板：{pname}"},
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "description": f"focus-pin 模板：{pname}",
                    "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"不支持的方法：{method}"},
        }
    except Exception as err:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps({"error": str(err)}, ensure_ascii=False),
                    }
                ],
                "isError": True,
            },
        }


def run_stdio() -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as err:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"JSON 解析错误：{err}"},
            }
            sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue

        resp = _handle_jsonrpc(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


class McpHttpHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        _log(f"HTTP {self.address_string()} - {format % args}")

    def _send_cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Mcp-Session-Id")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors()
        self.end_headers()

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/health":
            body = json.dumps({"ok": True, "server": SERVER_NAME, "version": SERVER_VERSION}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self._send_cors()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/mcp":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            req = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            body = json.dumps(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(err)}}
            ).encode("utf-8")
            self.send_response(400)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self._send_cors()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        resp = _handle_jsonrpc(req)
        if resp is None:
            self.send_response(202)
            self._send_cors()
            self.end_headers()
            return

        body = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._send_cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run_http(host: str, port: int) -> None:
    server = ThreadingHTTPServer((host, port), McpHttpHandler)
    _log(f"Streamable HTTP MCP 已启动：http://{host}:{port}/mcp（健康检查：/health）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _log("MCP HTTP 服务已停止。")
    finally:
        server.server_close()


def main() -> None:
    _load_dotenv(BASE_DIR / ".env")
    parser = argparse.ArgumentParser(description="focus-pin v3.1 标准 MCP Server（零第三方依赖）")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    if args.transport == "http":
        run_http(args.host, args.port)
    else:
        run_stdio()


if __name__ == "__main__":
    main()
