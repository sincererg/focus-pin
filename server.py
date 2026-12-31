"""focus-pin 轻量本地服务（纯 Python 3 标准库，无需 pip install）。

功能：
1. 托管 web/ 目录下的单页前端静态文件
2. GET  /api/status  返回当前运行模式（demo / live）与模型信息
3. POST /api/analyze 接收图片 Base64 并调用视觉模型返回关键信息标注
"""

import json
import mimetypes
import os
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import unquote, urlparse

from llm_client import analyze_image, resolve_runtime_config

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

# 限制单次请求体最大为 15 MB，防止超大图片占满内存
MAX_REQUEST_BYTES = 15 * 1024 * 1024

# 显式补全常见静态资源 MIME 类型（Windows 注册表有时会把 .js / .svg 识别错）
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
        # 去除包裹值的单引号或双引号
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


class FocusPinHandler(BaseHTTPRequestHandler):
    """处理前端静态资源与 /api/* 接口请求。"""

    def log_message(self, format: str, *args: Any) -> None:
        """简化控制台访问日志，只输出清晰的一行信息。"""
        print(f"[HTTP] {self.address_string()} - {format % args}")

    def _send_json(self, status_code: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_static_file(self, rel_path: str) -> None:
        """安全地从 web/ 目录读取并返回静态文件（防止 .. 目录穿越）。"""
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
        content_type = CONTENT_TYPES.get(ext) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = target.read_bytes()

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/status":
            cfg = resolve_runtime_config()
            self._send_json(
                200,
                {
                    "mode": cfg["mode"],
                    "provider": cfg["provider"],
                    "model": cfg["model"],
                    "hasApiKey": cfg["has_api_key"],
                },
            )
            return

        self._send_static_file(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/analyze":
            self._send_json(404, {"error": "未知接口路径。"})
            return

        # 校验请求体大小
        raw_length = self.headers.get("Content-Length", "0")
        try:
            content_length = int(raw_length)
        except ValueError:
            self._send_json(400, {"error": "无效的 Content-Length 请求头。"})
            return

        if content_length <= 0:
            self._send_json(400, {"error": "请求体为空，请上传图片后重试。"})
            return
        if content_length > MAX_REQUEST_BYTES:
            self._send_json(413, {"error": "图片体积过大（请控制在 10 MB 以内）。"})
            return

        try:
            raw_body = self.rfile.read(content_length)
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"error": "请求体不是合法的 JSON 格式。"})
            return

        image_b64 = str(payload.get("imageBase64", "")).strip()
        mime_type = str(payload.get("mimeType", "image/png")).strip() or "image/png"
        is_demo_image = bool(payload.get("isDemoImage", False))

        # 兼容前端直接传入 data:image/...;base64,xxxx 完整字符串
        if image_b64.startswith("data:") and "," in image_b64:
            header, image_b64 = image_b64.split(",", 1)
            if ";" in header:
                mime_type = header[5:].split(";", 1)[0] or mime_type

        if not image_b64 and not is_demo_image:
            self._send_json(400, {"error": "缺少图片数据 imageBase64。"})
            return

        try:
            result = analyze_image(
                image_b64=image_b64,
                mime_type=mime_type,
                is_demo_image=is_demo_image,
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
    mode_label = (
        f"在线 AI 模式（{cfg['provider']} / {cfg['model']}）"
        if cfg["mode"] == "live"
        else "演示模式（未检测到 API Key，返回内置示例标注）"
    )

    server = ThreadingHTTPServer((host, port), FocusPinHandler)
    print("=" * 56)
    print("  focus-pin 已启动！")
    print(f"  访问地址：http://{host}:{port}")
    print(f"  当前模式：{mode_label}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 56)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
