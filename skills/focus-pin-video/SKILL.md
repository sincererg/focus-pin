---
name: focus-pin-video
description: 面向板书讲题、实盘复盘、课程录屏与在线视频链接的反重力原生插件技能：支持直接拖入视频或发送视频链接（自动用 yt-dlp + FFmpeg 下载视频与字幕），提取渐进关键帧，区分结构/题目（problem）、步骤/操作（step）、圈画标记（mark）与口述口诀/策略（speech），在反重力侧栏直接生成交互式 HTML 讲义文档；当收到多个视频时额外汇总一份「跨视频统一规律与方法论总文档」。
---

# Focus-Pin 插件技能（链接自动下载 + 交互式讲义 + 多视频规律总结）

**默认直接在反重力内运行，不要求用户启动 `py server.py` 或打开外部浏览器网页。**

## 工作流

### 1. 输入获取（本地视频 / 在线链接）

- **本地视频或截图**：直接用 `read_file` 的 `VideoOptions`（`ContentLayers: ["frames", "transcript"]`，长视频分段读取；或配合 FFmpeg 抽关键帧核对屏幕文字/数字）。
- **在线视频链接（如 YouTube / B站）**：调用本机已安装的 `yt-dlp` 与 `FFmpeg` 下载至 `focus-pin/downloads/`：
  ```powershell
  py -m yt_dlp --remote-components ejs:github --js-runtimes "node:D:\node.exe" --write-subs --write-auto-subs --sub-lang "zh-Hans,zh-Hant,en" --convert-subs srt -f "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b" --merge-output-format mp4 -o "downloads/%(title)s [%(id)s].%(ext)s" "<视频URL>"
  ```
  - 若目标平台返回登录/反机器人验证，**立即停止并如实告知用户**，仅在用户主动提供合法会话凭证时使用临时 Netscape cookies 文件（存于 scratch 目录，下载结束第一时间删除，严禁写入仓库或公开分享）。

### 2. 单视频分析 → 反重力原生交互式讲义 Artifact

按推进顺序拆解成四类渐进注意点（不要揉成几句笼统摘要）：

| `kind` | 语义 | 适用内容 |
| --- | --- | --- |
| `problem` | 题目 / 结构背景 | 题干表达式、已知条件、行情大结构 |
| `step` | 步骤 / 关键操作 | 每一步新写板书、公式变形、开平仓明细与收益率 |
| `mark` | 圈画 / 箭头 / 关键位 | 圆圈、椭圆、下划线、手画箭头、背离/压力位 |
| `speech` | 口述 / 口诀 / 策略 | 解题口诀、易错提醒、风控心法与通法类比 |

直接在 artifact 目录生成自包含 HTML 讲义文档（遵循 `generative_ui` 规范：Tailwind allowlist、语义主题变量、无其他外部 CDN、无 `:root` 回退），包含时间轴切换、四色不遮挡标注、口述字幕条、点击取消/恢复联动、旁侧排版讲义与一键导出 `.md`。

### 3. 多视频批量输入 → 跨视频统一规律与方法论总文档

当用户发送**多个视频或链接**时：
1. 先按步骤 2 逐个视频生成分篇交互式讲义（记录各自的核心结论、关键数据与步骤）。
2. 最后额外汇总生成一份 **「跨视频统一规律与方法论总文档」**，包含：
   - 对比表格（各视频主题、核心方法、关键结论/数据）
   - 共性规律与可复用标准操作模板（SOP）
   - 高频易错点 / 风险清单与适用边界

### 4. 可选独立 Web 服务模式

仅当用户希望脱离反重力环境在浏览器独立使用时，引导运行 `py server.py` 访问 `http://127.0.0.1:8000`。
