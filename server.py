"""focus-pin v3 轻量本地服务（纯 Python 3 标准库，无需 pip install）。

功能：
1. 托管 web/ 目录下的单页前端静态文件（含零依赖板书防遮挡抽帧与旁侧实时讲义）
2. GET  /api/status          返回运行模式、模型信息、抽帧引擎与 ASR 引擎状态
3. GET  /api/video/demo      返回 v2 兼容的 3 帧 PPT 示例视频
4. GET  /api/lecture/demo    返回 v3 核心的 5 帧板书讲题三模态完整示例
5. POST /api/analyze         单图/单帧视觉定位标注
6. POST /api/analyze-lecture 多帧板书 + 圈画 + 语音三模态跨帧融合分析
7. POST /api/parse-subtitles 解析 .srt / .vtt / 时间戳文本并按帧对齐语音
"""

import json
import mimetypes
import os
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import unquote, urlparse

from audio_asr import align_transcript_to_frames, detect_asr_engines, parse_srt_or_vtt
from demo_data import get_demo_lecture_data, get_demo_video_manifest
from llm_client import analyze_image, analyze_lecture_frames, resolve_runtime_config
from video_extractor import detect_video_engines

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

# 支持一次提交多帧压缩后的关键帧 JPEG（上限 30 MB）
MAX_REQUEST_BYTES = 30 * 1024 * 1024

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
}


def load_dotenv(env_path: Path) -> None:
    """轻量读取根目录 .env 文件（不覆盖系统已有的环境变量）。"""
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


class FocusPinHandler(BaseHTTPRequestHandler):
    """处理前端静态资源与 /api/* 接口请求。"""

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[HTTP] {self.address_string()} - {format % args}")

    def _send_json(self, status_code: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            content_length = int(raw_length)
        except ValueError as err:
            raise ValueError("无效的 Content-Length 请求头。") from err
        if content_length <= 0:
            raise ValueError("请求体为空。")
        if content_length > MAX_REQUEST_BYTES:
            raise OverflowError("请求体积过大（请控制在 30 MB 以内）。")
        raw_body = self.rfile.read(content_length)
        try:
            return json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise ValueError("请求体不是合法的 JSON 格式。") from err

    def _send_static_file(self, rel_path: str) -> None:
        decoded = unquote(rel_path).lstrip("/")
        if not decoded:
            decoded = "index.html"
        target = (WEB_DIR / decoded).resolve()
        web_root = WEB_DIR.resolve()
        try:
            target.relative_to(web_root)
        except ValueError:
            self._send_json(403, {"error": "禁止访问目录外的路径。"})
            return
        if not target.is_file():
            self._send_json(404, {"error": f"未找到资源：{decoded}"})
            return

        ext = target.suffix.lower()
        content_type = (
            CONTENT_TYPES.get(ext)
            or mimetypes.guess_type(str(target))[0]
            or "application/octet-stream"
        )
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/status":
            cfg = resolve_runtime_config()
            self._send_json(
                200,
                {
                    "version": "3.0.0",
                    "mode": cfg["mode"],
                    "provider": cfg["provider"],
                    "model": cfg["model"],
                    "hasApiKey": cfg["has_api_key"],
                    "videoEngines": detect_video_engines(),
                    "asrEngines": detect_asr_engines(),
                },
            )
            return
        if path == "/api/video/demo":
            self._send_json(200, get_demo_video_manifest())
            return
        if path == "/api/lecture/demo":
            self._send_json(200, get_demo_lecture_data())
            return
        self._send_static_file(path)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path not in {"/api/analyze", "/api/analyze-lecture", "/api/parse-subtitles"}:
            self._send_json(404, {"error": "未知接口路径。"})
            return

        try:
            payload = self._read_json_body()
        except OverflowError as err:
            self._send_json(413, {"error": str(err)})
            return
        except ValueError as err:
            self._send_json(400, {"error": str(err)})
            return

        try:
            if path == "/api/parse-subtitles":
                subtitle_text = str(payload.get("subtitleText", ""))
                frames = payload.get("frames") or []
                segments = parse_srt_or_vtt(subtitle_text)
                aligned = align_transcript_to_frames(segments, frames)
                self._send_json(
                    200,
                    {"segmentCount": len(segments), "segments": segments, "frames": aligned},
                )
                return

            if path == "/api/analyze-lecture":
                frames = payload.get("frames") or []
                transcript = str(payload.get("transcript", ""))
                is_demo = bool(payload.get("isDemo", False))
                if not isinstance(frames, list) or (not frames and not is_demo):
                    self._send_json(400, {"error": "缺少待分析的关键帧列表 frames。"})
                    return
                result = analyze_lecture_frames(
                    frames=frames,
                    transcript_text=transcript,
                    is_demo=is_demo,
                )
                self._send_json(200, result)
                return

            # /api/analyze（单图 / 单帧）
            image_b64 = str(payload.get("imageBase64", "")).strip()
            mime_type = str(payload.get("mimeType", "image/png")).strip() or "image/png"
            is_demo_image = bool(payload.get("isDemoImage", False))
            try:
                demo_slide_index = int(payload.get("demoSlideIndex", 1) or 1)
            except (TypeError, ValueError):
                demo_slide_index = 1
            raw_ts = payload.get("frameTimestamp")
            frame_timestamp = str(raw_ts).strip() if raw_ts else None

            if image_b64.startswith("data:") and "," in image_b64:
                header, image_b64 = image_b64.split(",", 1)
                if ";" in header:
                    mime_type = header[5:].split(";", 1)[0] or mime_type
            if not image_b64 and not is_demo_image:
                self._send_json(400, {"error": "缺少图片数据 imageBase64。"})
                return

            result = analyze_image(
                image_b64=image_b64,
                mime_type=mime_type,
                is_demo_image=is_demo_image,
                demo_slide_index=demo_slide_index,
                frame_timestamp=frame_timestamp,
            )
            self._send_json(200, result)
        except urllib.error.URLError as err:
            self._send_json(502, {"error": f"网络连接失败，请检查接口地址或代理设置：{err.reason}"})
        except TimeoutError:
            self._send_json(504, {"error": "调用视觉模型超时，请稍后重试。"})
        except RuntimeError as err:
            self._send_json(502, {"error": str(err)})
        except Exception as err:
            self._send_json(500, {"error": f"服务器内部错误：{err}"})


def main() -> None:
    load_dotenv(BASE_DIR / ".env")
    host = os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = int(os.getenv("PORT", "8000"))
    except ValueError:
        port = 8000

    cfg = resolve_runtime_config()
    v_eng = detect_video_engines()
    a_eng = detect_asr_engines()
    mode_label = (
        f"在线 AI 模式（{cfg['provider']} / {cfg['model']}）"
        if cfg["mode"] == "live"
        else "演示模式（未检测到 API Key，可体验板书讲题完整示例）"
    )
    server = ThreadingHTTPServer((host, port), FocusPinHandler)
    print("=" * 64)
    print("  focus-pin v3.0 三模态渐进注意力工作台已启动！")
    print(f"  访问地址：http://{host}:{port}")
    print(f"  当前模式：{mode_label}")
    print(
        f"  抽帧引擎：浏览器原生(可用) | FFmpeg({'可用' if v_eng['ffmpeg'] else '未安装'}) | OpenCV({'可用' if v_eng['opencv'] else '未安装'})"
    )
    print(
        f"  语音引擎：字幕导入(可用) | faster-whisper({'可用' if a_eng['fasterWhisper'] else '未安装'}) | API({'已配置' if a_eng['openaiApi'] else '未配置'})"
    )
    print("  按 Ctrl+C 停止服务")
    print("=" * 64)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
