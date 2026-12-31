"""focus-pin v3.1 跨平台 AI 智能体插件安装与配置生成脚本（纯 Python 标准库）。

支持：
- --target antigravity : 同步安装到 ~/.gemini/config/plugins/focus-pin/
- --target codex       : 安装技能与脚本到 ~/.codex/skills/focus-pin-video/
- --print-config       : 打印可直接复制给 Claude Code / Claude Desktop /
                         Cursor / Windsurf / OpenAI Codex / ChatGPT Connectors 的配置片段
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _ignore_patterns(_directory, contents):
    ignored = set()
    for name in contents:
        if name in {"__pycache__", ".git", ".env", "keyframes", "output", "downloads", "tmp", "temp"}:
            ignored.add(name)
        elif name.endswith((".pyc", ".pyo", ".mp4", ".mov", ".mkv", ".webm", ".log")):
            ignored.add(name)
    return ignored


def install_antigravity() -> Path:
    dst = Path.home() / ".gemini" / "config" / "plugins" / "focus-pin"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(BASE_DIR, dst, ignore=_ignore_patterns, dirs_exist_ok=True)
    print(f"[OK] 已安装到 Antigravity 插件目录：{dst}")
    return dst


def install_codex() -> Path:
    dst = Path.home() / ".codex" / "skills" / "focus-pin-video"
    dst.mkdir(parents=True, exist_ok=True)
    skill_src = BASE_DIR / "skills" / "focus-pin-video" / "SKILL.md"
    shutil.copy2(skill_src, dst / "SKILL.md")
    for fname in ("mcp_server.py", "attention_trigger.py", "video_extractor.py", "audio_asr.py", "llm_client.py", "demo_data.py"):
        shutil.copy2(BASE_DIR / fname, dst / fname)
    print(f"[OK] 已安装到 OpenAI Codex Skill 目录：{dst}")
    return dst


def print_configs() -> None:
    py_exe = sys.executable.replace("\\", "/")
    mcp_script = (BASE_DIR / "mcp_server.py").resolve().as_posix()

    claude_desktop_cfg = {
        "mcpServers": {
            "focus-pin": {
                "command": py_exe,
                "args": [mcp_script],
            }
        }
    }

    print("=" * 64)
    print("  focus-pin v3.1 全平台 AI 智能体接入配置")
    print("=" * 64)
    print("\n[1] Claude Code（终端一条命令接入）")
    print(f'claude mcp add focus-pin -- "{py_exe}" "{mcp_script}"')

    print("\n[2] Claude Desktop / Cursor / Windsurf / Cline（粘贴到 MCP JSON 配置）")
    print(json.dumps(claude_desktop_cfg, ensure_ascii=False, indent=2))

    print("\n[3] OpenAI Codex CLI（粘贴到 ~/.codex/config.toml）")
    print("[mcp_servers.focus-pin]")
    print(f'command = "{py_exe}"')
    print(f'args = ["{mcp_script}"]')

    print("\n[4] ChatGPT Connectors / 远程 HTTP MCP 客户端")
    print(f'"{py_exe}" "{mcp_script}" --transport http --host 127.0.0.1 --port 8765')
    print("端点地址：http://127.0.0.1:8765/mcp  （公网接入需配合 HTTPS 隧道如 cloudflared）")
    print("=" * 64)


def main() -> None:
    parser = argparse.ArgumentParser(description="focus-pin v3.1 跨平台插件安装与配置生成器")
    parser.add_argument(
        "--target",
        choices=["antigravity", "codex"],
        default=None,
        help="将插件/技能直接安装到指定平台目录",
    )
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="打印所有主流 AI 智能体的 MCP 配置片段",
    )
    args = parser.parse_args()

    if args.target == "antigravity":
        install_antigravity()
    elif args.target == "codex":
        install_codex()

    if args.print_config or args.target is None:
        print_configs()


if __name__ == "__main__":
    main()
