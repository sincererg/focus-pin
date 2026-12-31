# focus-pin

> 基于视觉注意力的图片关键信息标注与总结（v1.0 最小可用版）

`focus-pin` 是一个**极简、零第三方依赖、开箱即用**的开源小工具。你只需上传一张本地图片（如 PPT 截图、教程画面、网页截图），AI 会模拟人类阅读时的视觉注意力，自动找出图中 **3–5 个最关键的信息区域**，并在原图上用**微小圆点编号 + 极淡高亮框**进行标注，同时在右侧生成可交互筛选与实时导出 Markdown 的结构化总结。

---

## 核心特性

- **零依赖、零构建环境**：后端仅使用 Python 3 标准库，前端为单页原生 HTML / CSS / JS，Windows 新手拉下代码就能直接运行，无需 `pip install` 或 `npm install`。
- **双协议视觉模型支持**：同时兼容 **OpenAI 格式**（OpenAI、通义千问 Qwen-VL、SiliconFlow、OpenRouter 等）与 **Google Gemini 原生格式**，全部通过环境变量配置，密钥绝不写死在代码里。
- **开箱即用的演示模式（Demo Mode）**：未配置 API Key 时自动返回内置示例标注，确保第一天拉下来就能零报错点开体验完整交互。
- **不遮挡画面的克制交互**：
  - 默认仅渲染微圆点编号与极淡边框，标题气泡悬停才显示，不挡住原图文字。
  - 点击图片上的标注或右侧总结卡片，即可实时「取消 / 恢复」该条信息。
  - 可选切换“隐藏已取消标注”（默认变灰弱化，勾选后彻底隐藏）。
  - 右侧总结列表与 **Markdown 导出文本** 实时同步更新，支持一键复制或下载 `.md` 文件。
- **归一化坐标适配任意分辨率**：后端对模型输出做严格 JSON 提取、千分比自动转换与 `[0, 1]` 边界裁剪，确保不同分辨率和窗口缩放下标注框依然严丝合缝。
- **多种快捷上传方式**：支持点击选择文件、拖拽图片、页面内 `Ctrl+V` 直接粘贴截图，以及一键加载内置示例图。

---

## 目录结构

```text
focus-pin/
├── server.py           # 轻量后端服务（纯 Python 标准库：静态托管 + /api/status + /api/analyze）
├── llm_client.py       # 视觉模型调用层（OpenAI / Gemini 双格式 + JSON 提取 + 归一化坐标清洗）
├── demo_data.py        # 演示模式内置数据（无 API Key 时自动回退）
├── .env.example        # 环境变量配置模板
├── .gitignore          # 忽略 .env、__pycache__、临时文件等
├── README.md           # 中文项目说明文档
└── web/                # 单页原生前端（无构建工具）
    ├── index.html      # 页面结构
    ├── style.css       # 极简浅色风格与标注样式
    ├── app.js          # 上传、坐标渲染、双向取消/恢复联动与 Markdown 导出
    └── demo-slide.svg  # 内置矢量示例 PPT 图（与演示模式坐标精确对齐）
```

---

## 快速开始

### 1. 直接体验（无需 API Key）

进入 `focus-pin` 目录，执行一条命令即可启动：

```powershell
cd focus-pin
python server.py
```

看到启动提示后，用浏览器打开 **http://127.0.0.1:8000**，点击「体验示例图」或上传本地图片即可完整体验演示模式。

> 小提示：如果你暂时还没安装 Python 3，也可以直接双击打开 `focus-pin/web/index.html`，前端内置了离线演示模式，照样可以点击体验标注与 Markdown 导出。

### 2. 接入真实 AI 视觉模型（2 步）

1. 复制 `.env.example` 为 `.env`。
2. 在 `.env` 中填入任意一个支持视觉输入的 API Key（二选一即可），然后重新运行 `python server.py`。

---

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | 本地服务监听地址 |
| `PORT` | `8000` | 本地服务端口 |
| `LLM_PROVIDER` | `auto` | 可选 `auto`（优先 OpenAI，其次 Gemini）/ `openai` / `gemini` |
| `OPENAI_API_KEY` | 空 | OpenAI 或兼容网关的 API Key |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI 兼容接口基地址 |
| `OPENAI_MODEL` | `gpt-4o-mini` | 支持视觉输入的模型名称 |
| `GEMINI_API_KEY` | 空 | Google Gemini API Key |
| `GEMINI_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` | Gemini 原生接口基地址 |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini 多模态模型名称 |

### 配置示例 A：OpenAI 兼容格式

```env
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-your-key-here
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
```

### 配置示例 B：Google Gemini 原生格式

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=your-gemini-key-here
GEMINI_MODEL=gemini-2.5-flash
```

> 安全提醒：`.env` 已写入 `.gitignore`，请勿把真实 API Key 提交到公开仓库。Gemini 鉴权通过 `x-goog-api-key` 请求头传递，避免密钥出现在 URL 查询参数中。

---

## 实现原理简述（适合阅读源码与简历讲解）

1. **视觉定位 Prompt 设计**：在 `llm_client.py` 中约束模型仅返回严格 JSON 对象，每条标注包含 `id`、`bbox: [x1, y1, x2, y2]`（0~1 归一化坐标）、`title`（≤10 字）与 `summary`（≤30 字）。
2. **模型输出容错与清洗**：
   - 自动剥离模型可能附带的 Markdown 代码块（` ```json `）。
   - 若第三方 OpenAI 兼容网关不支持 `response_format`，自动移除该参数重试一次。
   - 若模型返回 `0~1000` 千分比坐标，自动除 `1000` 归一到 `[0, 1]`，并修正颠倒坐标、裁剪越界值、保证最小框尺寸。
3. **精准叠加与无遮挡前端**：前端 `.image-frame` 紧贴 `<img>` 实际渲染尺寸，通过百分比定位（`left/top/width/height`）渲染标注框，任何窗口缩放都不会错位；内置 SVG 示例图发送给真实 AI 前会通过 `<canvas>` 自动光栅化为 PNG。
4. **单向数据流状态同步**：所有「取消 / 恢复」操作只修改 `state.items[i].enabled`，再统一触发标注层、卡片列表与 Markdown 文本框重渲染，保证三处视图始终一致。

---

## v2 扩展计划

当前 v1 专注打磨单张图片的最小可用闭环，后续计划按以下方向演进：

- **视频关键帧抽取**：接入 FFmpeg 或 OpenCV，对教程视频 / 录屏课程做镜头切换检测与帧差去重，自动提取有价值的关键帧。
- **时间轴串联与批处理**：为每个关键帧保留时间戳，批量调用视觉定位标注，一键生成带时间锚点和截图引用的完整学习笔记（Markdown）。
- **标注微调与持久化**：支持手动拖拽调整标注框、编辑总结文案，以及本地 `localStorage` 历史记录保存。

---

## License

MIT
