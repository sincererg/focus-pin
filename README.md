# focus-pin v3

> **板书 · 圈画 · 语音** — 三模态渐进注意力工作台 & 旁侧实时讲义生成器

`focus-pin v3.0` 专为**教学讲题视频、黑板/白板推导录屏与课程 PPT** 重构。不再把整块黑板粗暴压成几句摘要，而是按讲题推进顺序拆解出四类渐进注意点，并在画面旁侧实时排版出可直接复习的结构化讲义文档：

- **题目（`problem`，蓝）**：自动捕捉题干表达式、已知条件与求解目标
- **板书步骤（`step`，绿）**：每一步新写的公式变形、定义域、推导与最终结论各自独立成点
- **圈画/箭头（`mark`，琥珀）**：单独识别老师画的圆圈、椭圆、下划线与箭头指向
- **口述/口诀（`speech`，紫）**：对齐对应时间段老师说的话，提炼易错提醒与通法口诀

---

## 参考的 GitHub 开源方案

v3 融合了以下开源项目的核心工程设计（主工程零强制第三方依赖，按需扩展）：

- **`JefferyHcool/BiliNote`**：时间戳跳帧截图与结构化 Markdown 笔记生成思路
- **`mizorewww/course2md`**：课程画面变化与语音字幕按时间段绑定的图文讲义思路
- **`manuel-amado/video2doc`**：自适应场景检测 + 本地多模态视觉模型融合分析流程
- **`drpwchen/lecture-to-notes`**：面向黑板/白板授课的增量板书检测与防遮挡思路
- **`Breakthrough/PySceneDetect`**：自适应采样与变化阈值检测

---

## 目录结构

```text
focus-pin/
├── server.py                      # 轻量后端（纯 Python 标准库：静态托管 + /api/lecture/demo + /api/analyze-lecture + /api/parse-subtitles）
├── llm_client.py                  # 多模态调用层（OpenAI / Gemini 双格式 + 跨帧三模态融合 Prompt）
├── video_extractor.py             # 智能抽帧 CLI（blackboard 防遮挡增量 / slides 翻页 + dHash 去重）
├── audio_asr.py                   # 语音转写与字幕对齐（SRT / VTT / `[MM:SS]` 解析 + 按需探测 Whisper）
├── demo_data.py                   # 内置 5 帧板书讲题三模态完整演示数据
├── requirements-video.txt         # 可选命令行依赖（opencv-python-headless + faster-whisper）
├── plugin.json                    # Antigravity / AI 插件清单（v3.0.0）
├── assets/logo.svg                # 插件图标
├── skills/focus-pin-video/
│   └── SKILL.md                   # 反重力 / Codex 通用技能规范
└── web/                           # 单页原生前端（零构建环境，Windows 友好）
    ├── index.html                 # 双栏三模态工作台（左画布+口述条+时间轴 / 右注意点列表+旁侧讲义）
    ├── style.css                  # 四色语义标注与讲义排版样式
    ├── video-extractor.js         # 浏览器零依赖板书防遮挡抽帧 + 纯 JS 字幕对齐
    ├── app.js                     # 双向取消/恢复、时间戳跳帧与实时讲义同步渲染
    ├── demo-board-1.svg ~ 5.svg   # 5 帧渐进绿板板书讲题示例图
    └── demo-slide.svg ~ 3.svg     # 保留的 PPT 示例图
```

---

## 两种运行方式

### 方式一：反重力（Antigravity）原生插件模式（默认推荐，无需开单独网页）

将本仓库放入 `%USERPROFILE%\.gemini\config\plugins\focus-pin\` 后，直接把教学视频或**在线视频链接**发进反重力聊天栏：
1. 发链接时自动调用 `yt-dlp + FFmpeg` 下载视频与字幕；随后 AI 触发 `focus-pin-video` 技能，拆解**题目 / 板书步骤 / 圈画箭头 / 老师口述**四类渐进注意点。
2. 直接在反重力侧栏生成一份**自包含的交互式 HTML 讲义文档**（内置时间轴、点击取消/恢复标注、老师原话字幕条、旁侧排版讲义与一键导出 `.md`），无需启动 `server.py` 或打开浏览器。
3. 一次发送**多个视频或链接**时，会在逐篇生成分篇讲义后额外汇总一份 **「跨视频统一规律与方法论总文档」**。

### 方式二：独立网页端（可选，脱离反重力环境使用）

```powershell
cd focus-pin
py server.py
```

浏览器打开 http://127.0.0.1:8000 后：
1. 点击右上角绿色的 **「体验板书讲题示例」**，立刻看到 5 帧渐进绿板板书 + 7 个三模态注意点 + 老师口述字幕条。
2. 切换到右侧 **「旁侧文档（实时讲义）」** 标签页，查看自动生成的结构化讲义（支持「排版阅读 / Markdown 源码」切换与一键导出 `.md`）。
3. 点击画面上的任意标注框/圆点或取消某帧复选框，旁侧文档会实时同步更新。
4. 直接拖入本地 `.mp4` / `.webm` 视频即可在浏览器本地完成**板书防遮挡抽帧**；点击 **「导入/编辑语音稿」** 可导入 `.srt` / `.vtt` 或粘贴带时间戳逐字稿按帧对齐。

### 2. 接入真实 AI 多模态分析

复制 `.env.example` 为 `.env`，填入 `OPENAI_API_KEY`（如 `gpt-4o-mini` / `Qwen-VL`）或 `GEMINI_API_KEY`（如 `gemini-2.5-flash`），重启 `py server.py`。上传真实视频后点击 **「三模态融合分析」**，即可一次把关键帧画面与对齐后的老师口述发给模型，自动完成板书 OCR、圈画定位与旁侧讲义提炼。

### 3. 命令行批处理（可选安装 OpenCV / faster-whisper）

```powershell
# 免视频直接生成 v3 板书讲题示例清单与 summary.md
py video_extractor.py --demo --out keyframes --json

# 可选：安装本地 OpenCV 防遮挡抽帧与 faster-whisper 离线转写
pip install -r requirements-video.txt

# 真实视频抽帧 + 字幕对齐 / 自动 ASR
py video_extractor.py lecture.mp4 --mode blackboard --srt lecture.srt --out keyframes
py video_extractor.py lecture.mp4 --mode blackboard --asr --analyze --out keyframes
```

---

## 安装为 Antigravity 插件

项目已按规范内置 `plugin.json`、`assets/logo.svg` 与 `skills/focus-pin-video/SKILL.md`，放入 `%USERPROFILE%\.gemini\config\plugins\focus-pin\` 即可在插件管理页启用。

## License

MIT
