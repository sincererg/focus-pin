# focus-pin v3.1

> **任何 AI 智能体都能安装的通用视觉讲义插件** — 标准 MCP Server（stdio + HTTP）+ `SKILL.md` + 零依赖网页端

`focus-pin` 面向**教学讲题视频、黑板/白板推导录屏、实盘复盘与课程 PPT**，将画面拆解为四类渐进注意点：
- **题目 / 结构（`problem`，蓝）**
- **板书步骤 / 关键操作（`step`，绿）**
- **圈画 / 箭头 / 关键位（`mark`，琥珀）**
- **口述 / 口诀 / 策略（`speech`，紫）**

从 **v3.1.0** 起，项目内置了**纯 Python 3 标准库、零第三方依赖的标准 MCP Server**（`mcp_server.py`），一次编写即可接入 **Antigravity、Claude Code、Claude Desktop、OpenAI Codex、Cursor、Windsurf、Cline 及 ChatGPT Connectors**。

---

## 全平台 AI 智能体安装对照表

先克隆仓库：

```powershell
git clone https://github.com/sincererg/focus-pin.git
cd focus-pin
```

一键打印适合你本机路径的全部平台配置片段：

```powershell
python install.py --print-config
```

| 平台 | 接入方式（最简） | 协议 / 清单 |
| --- | --- | --- |
| **Antigravity（反重力）** | `python install.py --target antigravity` | `plugin.json` + `mcp_config.json` + `skills/` |
| **Claude Code** | `claude mcp add focus-pin -- python /绝对路径/mcp_server.py`（或克隆后直接识别 `.claude-plugin/plugin.json` & `.mcp.json`） | MCP stdio + `.claude-plugin/plugin.json` |
| **Claude Desktop** | 将 `install.py --print-config` 输出的 JSON 粘贴进 `claude_desktop_config.json` | MCP stdio |
| **OpenAI Codex CLI** | `python install.py --target codex`（安装 Skill）+ 将 `[mcp_servers.focus-pin]` 粘贴进 `~/.codex/config.toml` | MCP stdio + `AGENTS.md` + `SKILL.md` |
| **Cursor / Windsurf / Cline** | 打开本仓库直接识别 `.mcp.json`，或粘贴 `install.py --print-config` 输出的 JSON | MCP stdio |
| **ChatGPT Connectors / 远程客户端** | `python mcp_server.py --transport http --host 127.0.0.1 --port 8765`（公网接入配合 HTTPS 隧道如 `cloudflared`） | Streamable HTTP `/mcp` |
| **独立网页端（无需任何 AI 客户端）** | `python server.py` 打开 `http://127.0.0.1:8000` | 原生 HTML/CSS/JS |

> 小提示：在 Windows 上如果 `python` 命令指向 Microsoft Store 占位符，请先在系统设置关闭「应用执行别名」，或改用 `install.py --print-config` 输出的完整 `python.exe` 路径。

---

## MCP 暴露的 6 个标准工具

| 工具名 | 作用 |
| --- | --- |
| `focus_pin_status` | 检查 API Key、FFmpeg/OpenCV、Whisper/ASR 与 `yt-dlp` 可用性 |
| `focus_pin_download_video` | 调用本机 `yt-dlp + FFmpeg` 下载公开在线视频与字幕至 `downloads/` |
| `focus_pin_extract_keyframes` | 板书防遮挡增量抽帧 / PPT 翻页抽帧 + dHash 去重（传 `demo=true` 免视频体验） |
| `focus_pin_analyze_image` | 对单张图片/截图输出 3–5 个归一化 `[x1, y1, x2, y2]` 关键区域与总结 |
| `focus_pin_parse_subtitles` | 解析 `.srt` / `.vtt` / `[MM:SS] 文本` 并按帧时间区间对齐挂载 |
| `focus_pin_generate_handout` | 将四类渐进注意点汇编为结构化 Markdown 讲义并可选落盘 |

内置 2 个 MCP Prompt 模板：`analyze_video_lecture`（单视频三模态复盘）、`summarize_multi_video_patterns`（多视频跨篇统一规律与方法论总文档）。

---

## 目录结构

```text
focus-pin/
├── mcp_server.py                  # 标准 MCP Server（纯标准库，支持 stdio + HTTP /mcp）
├── install.py                     # 跨平台插件安装与配置生成脚本
├── plugin.json                    # Antigravity 插件清单（v3.1.0）
├── mcp_config.json                # Antigravity MCP 配置
├── .mcp.json                      # Claude Code / Cursor 通用 MCP 配置
├── .claude-plugin/plugin.json     # Claude Code 插件清单
├── AGENTS.md / CLAUDE.md          # 通用智能体操作指令
├── skills/focus-pin-video/
│   └── SKILL.md                   # 链接下载 + 渐进讲义 + 多视频规律总结工作流
├── server.py                      # 可选独立网页后端（纯 Python 标准库）
├── llm_client.py                  # OpenAI / Gemini 双格式视觉模型调用层
├── video_extractor.py             # 防遮挡板书增量抽帧 CLI（FFmpeg / OpenCV）
├── audio_asr.py                   # 字幕解析对齐与 Whisper ASR 按需探测
├── demo_data.py                   # 内置 5 帧板书讲题完整示例数据
├── requirements-video.txt         # 可选命令行依赖（OpenCV + faster-whisper）
└── web/                           # 单页原生前端（零构建环境）
```

---

## 环境变量说明（可选，接入真实视觉 API）

复制 `.env.example` 为 `.env`，填入任意一组 Key 即可启用真实 AI 识别（不填也可直接用内置演示模式体验）：

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `LLM_PROVIDER` | `auto` | `auto` / `openai` / `gemini` |
| `OPENAI_API_KEY` | 空 | OpenAI 或兼容网关 API Key |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI 兼容接口地址 |
| `OPENAI_MODEL` | `gpt-4o-mini` | 视觉模型名称 |
| `GEMINI_API_KEY` | 空 | Google Gemini API Key |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini 多模态模型名称 |

## License

MIT
