/**
 * focus-pin v3 前端主逻辑（原生 JS，无构建依赖）
 *
 * 核心能力：
 * 1. 板书讲题三模态示例（题目注意点 + 逐步板书 OCR + 黄色圈画/箭头 + 老师口述）
 * 2. 浏览器原生防遮挡板书增量抽帧 & PPT 翻页抽帧
 * 3. 导入/粘贴 .srt / .vtt / `[MM:SS] 文本` 语音稿，按时间轴精准对齐到每帧
 * 4. 旁侧实时结构化讲义文档（排版阅读 / Markdown 源码 / 一键复制与导出）
 * 5. 完整兼容 v1 单图上传/粘贴/标注模式与离线 file:// 打开
 */

"use strict";

const KIND_LABELS = {
  problem: "题目",
  step: "步骤",
  mark: "圈画",
  speech: "口诀",
};

// 离线兜底板书讲题三模态演示数据（双击 index.html 也能完整体验）
const OFFLINE_LECTURE_FRAMES = [
  {
    id: 1, timestamp: 12, timestampLabel: "00:12", startSec: 0, endSec: 22, sceneScore: 1.0,
    fileName: "demo-board-1.svg",
    speechSegment: "来看黑板上的这道题，难倒了很多同学。设函数 f(x) 等于 (x+1)² 除以 (x²+1)，最大值是 M，最小值是 m，问 M+m 等于多少。",
  },
  {
    id: 2, timestamp: 32, timestampLabel: "00:32", startSec: 22, endSec: 49, sceneScore: 0.41,
    fileName: "demo-board-2.svg",
    speechSegment: "求这种题必须先观察函数特征。分母 x²+1 恒正，所以定义域是全体实数 (-∞, +∞)，关于原点对称。",
  },
  {
    id: 3, timestamp: 66, timestampLabel: "01:06", startSec: 49, endSec: 84, sceneScore: 0.56,
    fileName: "demo-board-3.svg",
    speechSegment: "先把分子展开成 x²+2x+1，上面有 x²+1 下面也有 x²+1，当成整体除下来，就变形为 1 + 2x/(x²+1)。",
  },
  {
    id: 4, timestamp: 102, timestampLabel: "01:42", startSec: 84, endSec: 125, sceneScore: 0.64,
    fileName: "demo-board-4.svg",
    speechSegment: "原函数本身既非奇也非偶，但你看我圈出来的这一块 2x/(x²+1)，满足 f(-x) = -f(x)，它是奇函数！图像一定关于原点 (0,0) 对称，看出来就能秒解！",
  },
  {
    id: 5, timestamp: 170, timestampLabel: "02:50", startSec: 125, endSec: 173, sceneScore: 0.72,
    fileName: "demo-board-5.svg",
    speechSegment: "再加 1 就是上加下减，把对称中心 (0,0) 向上平移 1 个单位到 (0,1)。所以最大值点与最小值点也关于 (0,1) 对称，M+m = 2×1 = 2。",
  },
];

const OFFLINE_LECTURE_POINTS = [
  {
    id: 1, frameIndex: 0, timestamp: "00:12", kind: "problem", bbox: [0.06, 0.16, 0.94, 0.30],
    title: "题干与求解目标",
    boardText: "设函数 f(x) = (x+1)² / (x²+1) 的最大值为 M，最小值为 m，求 M + m",
    drawnMark: "黄色圆圈圈出 M、m，下划线标出求解目标 M+m",
    speechNote: "老师提醒：求最值和时不要盲目展开求导，先观察函数结构与奇偶对称特征。",
    summary: "明确题干函数与求解目标 M + m。",
  },
  {
    id: 2, frameIndex: 1, timestamp: "00:32", kind: "step", bbox: [0.46, 0.34, 0.88, 0.44],
    title: "步骤1：确认定义域",
    boardText: "定义域：(-∞, +∞)",
    drawnMark: "在原函数右侧写下定义域范围",
    speechNote: "老师强调：分母 x²+1 恒大于 0，定义域为全体实数，满足讨论奇偶性的对称前提。",
    summary: "确认定义域为全体实数，关于原点对称。",
  },
  {
    id: 3, frameIndex: 2, timestamp: "01:06", kind: "step", bbox: [0.08, 0.44, 0.44, 0.64],
    title: "步骤2：分离常数",
    boardText: "f(x) = (x²+2x+1)/(x²+1) = 1 + 2x/(x²+1)",
    drawnMark: "对齐等号分两行展开并拆出常数 1",
    speechNote: "老师口述：把分子里的 x²+1 当成整体除下来，拆成常数 1 加上分式 2x/(x²+1)。",
    summary: "展开分子并分离出常数 1 与分式项。",
  },
  {
    id: 4, frameIndex: 3, timestamp: "01:42", kind: "mark", bbox: [0.16, 0.54, 0.84, 0.69],
    title: "圈画：局部奇函数",
    boardText: "g(x) = 2x/(x²+1) → 奇函数 → 关于 (0, 0) 对称",
    drawnMark: "黄色椭圆圈出 2x/(x²+1)，两条箭头分别指向「奇」与「关于 (0,0) 对称」",
    speechNote: "老师重点强调：原函数本身不具奇偶性，但圈出来的这块满足 f(-x)=-f(x)，关于原点对称，看出来就能秒解！",
    summary: "圈出局部奇函数项并指向原点对称性质。",
  },
  {
    id: 5, frameIndex: 4, timestamp: "02:14", kind: "step", bbox: [0.08, 0.72, 0.58, 0.81],
    title: "步骤3：平移对称中心",
    boardText: "⇒ f(x) 关于 (0, 1) 对称",
    drawnMark: "双箭头推出对称中心坐标 (0, 1)",
    speechNote: "老师口诀：常数项 +1 符合「上加下减」，把对称中心 (0,0) 整体向上平移 1 个单位到 (0,1)。",
    summary: "加 1 向上平移，对称中心变为 (0, 1)。",
  },
  {
    id: 6, frameIndex: 4, timestamp: "02:50", kind: "step", bbox: [0.08, 0.83, 0.56, 0.93],
    title: "步骤4：秒解最值和",
    boardText: "∴ M + m = 2 × 1 = 2",
    drawnMark: "双下划线突出最终答案 2",
    speechNote: "老师总结：图像关于 (0,1) 中心对称，最大值点与最小值点也必关于 (0,1) 对称，两者之和等于纵坐标的 2 倍。",
    summary: "最值点中心对称，秒得 M + m = 2。",
  },
  {
    id: 7, frameIndex: 4, timestamp: "02:50", kind: "speech", bbox: [0.60, 0.72, 0.93, 0.93],
    title: "通法口诀提炼",
    boardText: "中心对称函数 (a, b) ⇒ f_max + f_min = 2b",
    drawnMark: "板书右下角方法总结框",
    speechNote: "老师类比：求中心对称最值和，与已知两点求中点纵坐标完全同一道理。",
    summary: "提炼中心对称最值和通用公式 2b。",
  },
];

const OFFLINE_DEMO_SLIDE_ITEMS = [
  { id: 1, bbox: [0.05, 0.06, 0.95, 0.21], title: "核心标题与目标", summary: "定义基于视觉注意力的图片关键信息标注系统核心目标。" },
  { id: 2, bbox: [0.05, 0.26, 0.56, 0.68], title: "三步处理流水线", summary: "展示图片输入、视觉模型定位与交互式总结的完整链路。" },
  { id: 3, bbox: [0.60, 0.26, 0.95, 0.68], title: "核心设计指标", summary: "列出归一化坐标、零构建前端与演示回退等工程特性。" },
  { id: 4, bbox: [0.05, 0.74, 0.95, 0.92], title: "版本演进结论", summary: "单图版本开箱即用，后续将扩展视频关键帧自动抽取。" },
];

// 全局状态
const state = {
  mediaType: "none", // none | image | video
  sourceName: "",
  videoFile: null,
  videoDuration: 0,
  isDemoLecture: false,
  frames: [], // [{ id, timestamp, timestampLabel, startSec, endSec, sceneScore, fileName, dataUrl, mimeType, speechSegment, enabled }]
  activeFrameIndex: 0,
  points: [], // 统一的渐进注意力节点数组
  transcript: "",
  hoveredId: null,
  hideDisabled: false,
  isAnalyzing: false,
  activeTab: "points", // points | doc
  pointScope: "all", // all | frame
  docView: "rich", // rich | md
};

// 缓存 DOM 节点
const el = {
  modeBadge: document.getElementById("modeBadge"),
  tryLectureBtn: document.getElementById("tryLectureBtn"),
  tryDemoBtn: document.getElementById("tryDemoBtn"),
  uploadBtn: document.getElementById("uploadBtn"),
  stageToolbar: document.getElementById("stageToolbar"),
  imageName: document.getElementById("imageName"),
  imageResolution: document.getElementById("imageResolution"),
  hideDisabledToggle: document.getElementById("hideDisabledToggle"),
  changeImageBtn: document.getElementById("changeImageBtn"),
  videoControls: document.getElementById("videoControls"),
  extractModeSelect: document.getElementById("extractModeSelect"),
  maxFramesSelect: document.getElementById("maxFramesSelect"),
  thresholdSelect: document.getElementById("thresholdSelect"),
  reextractBtn: document.getElementById("reextractBtn"),
  toggleTranscriptBtn: document.getElementById("toggleTranscriptBtn"),
  analyzeLectureBtn: document.getElementById("analyzeLectureBtn"),
  transcriptDrawer: document.getElementById("transcriptDrawer"),
  importSrtBtn: document.getElementById("importSrtBtn"),
  alignSpeechBtn: document.getElementById("alignSpeechBtn"),
  closeTranscriptBtn: document.getElementById("closeTranscriptBtn"),
  transcriptInput: document.getElementById("transcriptInput"),
  srtFileInput: document.getElementById("srtFileInput"),
  extractProgress: document.getElementById("extractProgress"),
  extractProgressFill: document.getElementById("extractProgressFill"),
  extractProgressText: document.getElementById("extractProgressText"),
  dropzone: document.getElementById("dropzone"),
  dropzoneLectureBtn: document.getElementById("dropzoneLectureBtn"),
  dropzoneUploadBtn: document.getElementById("dropzoneUploadBtn"),
  dropzoneDemoBtn: document.getElementById("dropzoneDemoBtn"),
  canvasArea: document.getElementById("canvasArea"),
  previewImage: document.getElementById("previewImage"),
  annotationLayer: document.getElementById("annotationLayer"),
  loadingOverlay: document.getElementById("loadingOverlay"),
  loadingText: document.getElementById("loadingText"),
  frameSpeechBar: document.getElementById("frameSpeechBar"),
  frameSpeechText: document.getElementById("frameSpeechText"),
  timelineBar: document.getElementById("timelineBar"),
  timelineMeta: document.getElementById("timelineMeta"),
  timelineList: document.getElementById("timelineList"),
  noticeBanner: document.getElementById("noticeBanner"),
  tabPointsBtn: document.getElementById("tabPointsBtn"),
  tabDocBtn: document.getElementById("tabDocBtn"),
  activeCount: document.getElementById("activeCount"),
  pointsPane: document.getElementById("pointsPane"),
  docPane: document.getElementById("docPane"),
  scopeAllBtn: document.getElementById("scopeAllBtn"),
  scopeFrameBtn: document.getElementById("scopeFrameBtn"),
  restoreAllBtn: document.getElementById("restoreAllBtn"),
  summaryList: document.getElementById("summaryList"),
  docViewRichBtn: document.getElementById("docViewRichBtn"),
  docViewMdBtn: document.getElementById("docViewMdBtn"),
  docRichPreview: document.getElementById("docRichPreview"),
  markdownOutput: document.getElementById("markdownOutput"),
  copyMdBtn: document.getElementById("copyMdBtn"),
  downloadMdBtn: document.getElementById("downloadMdBtn"),
  fileInput: document.getElementById("fileInput"),
  toast: document.getElementById("toast"),
};

let toastTimer = null;

function showToast(msg) {
  el.toast.textContent = msg;
  el.toast.classList.add("is-visible");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.remove("is-visible"), 2200);
}

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setModeBadge(mode, label) {
  el.modeBadge.textContent = label;
  el.modeBadge.classList.remove("is-demo", "is-live");
  el.modeBadge.classList.add(mode === "live" ? "is-live" : "is-demo");
}

function setNotice(text, type = "demo") {
  if (!text) {
    el.noticeBanner.classList.add("hidden");
    el.noticeBanner.textContent = "";
    return;
  }
  el.noticeBanner.textContent = text;
  el.noticeBanner.classList.remove("hidden", "is-live", "is-error");
  if (type === "live") el.noticeBanner.classList.add("is-live");
  if (type === "error") el.noticeBanner.classList.add("is-error");
}

function setLoading(loading, text = "正在执行三模态分析...") {
  state.isAnalyzing = loading;
  el.loadingText.textContent = text;
  el.loadingOverlay.classList.toggle("hidden", !loading);
  el.analyzeLectureBtn.disabled = loading;
  el.reextractBtn.disabled = loading || !state.videoFile;
}

function setExtractProgress(visible, pct = 0, text = "") {
  el.extractProgress.classList.toggle("hidden", !visible);
  el.extractProgressFill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  if (text) el.extractProgressText.textContent = text;
}

function normalizePoints(rawPoints) {
  return (Array.isArray(rawPoints) ? rawPoints : []).map((p, i) => ({
    id: p.id ?? i + 1,
    frameIndex: Number.isInteger(p.frameIndex) ? p.frameIndex : 0,
    timestamp: String(p.timestamp || ""),
    kind: ["problem", "step", "mark", "speech"].includes(p.kind) ? p.kind : "step",
    bbox: Array.isArray(p.bbox) && p.bbox.length === 4 ? p.bbox : [0.1, 0.1, 0.9, 0.9],
    title: String(p.title || `注意点 ${i + 1}`),
    boardText: String(p.boardText || ""),
    drawnMark: String(p.drawnMark || ""),
    speechNote: String(p.speechNote || ""),
    summary: String(p.summary || ""),
    enabled: p.enabled !== false,
  }));
}

async function fetchStatus() {
  if (window.location.protocol === "file:") {
    setModeBadge("offline", "离线演示模式");
    return;
  }
  try {
    const resp = await fetch("/api/status", { cache: "no-store" });
    if (!resp.ok) throw new Error("status failed");
    const data = await resp.json();
    if (data.mode === "live") {
      setModeBadge("live", `AI 模式 · ${data.provider} / ${data.model}`);
    } else {
      setModeBadge("demo", "演示模式（未配置 API Key）");
    }
  } catch {
    setModeBadge("offline", "离线演示模式");
  }
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}

function readFileAsText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取字幕失败"));
    reader.readAsText(file, "utf-8");
  });
}

function prepareImageForApi(dataUrl, mimeType, maxDim = 1280) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const srcW = img.naturalWidth || 960;
      const srcH = img.naturalHeight || 600;
      const scale = Math.min(1, maxDim / Math.max(srcW, srcH));
      const isSvg = mimeType === "image/svg+xml" || dataUrl.startsWith("data:image/svg+xml");
      if (!isSvg && scale >= 1) {
        resolve({ base64: (dataUrl.split(",")[1] || ""), mimeType: mimeType || "image/jpeg" });
        return;
      }
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(srcW * scale));
      canvas.height = Math.max(1, Math.round(srcH * scale));
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const outMime = isSvg ? "image/png" : "image/jpeg";
      const outUrl = canvas.toDataURL(outMime, 0.85);
      resolve({ base64: (outUrl.split(",")[1] || ""), mimeType: outMime });
    };
    img.onerror = () => reject(new Error("图片解析失败"));
    img.src = dataUrl;
  });
}

async function fetchSvgAsDataUrl(fileName) {
  if (window.location.protocol === "file:") return fileName;
  try {
    const resp = await fetch(fileName);
    if (!resp.ok) throw new Error("failed");
    const svgText = await resp.text();
    return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgText)}`;
  } catch {
    return fileName;
  }
}

function getActiveFrame() {
  return state.frames[state.activeFrameIndex] || null;
}

function isPointActive(point) {
  const frame = state.frames[point.frameIndex];
  return point.enabled && (!frame || frame.enabled);
}

function showCurrentFrameImage() {
  const frame = getActiveFrame();
  if (!frame) return;
  el.dropzone.classList.add("hidden");
  el.stageToolbar.classList.remove("hidden");
  el.canvasArea.classList.remove("hidden");

  const isVideo = state.mediaType === "video";
  el.videoControls.classList.toggle("hidden", !isVideo);
  el.timelineBar.classList.toggle("hidden", !isVideo);
  el.reextractBtn.disabled = !state.videoFile || state.isAnalyzing;

  el.imageName.textContent = isVideo
    ? `${state.sourceName} · [${frame.timestampLabel}]`
    : state.sourceName;
  el.imageResolution.textContent = "";
  el.previewImage.onload = () => {
    if (el.previewImage.naturalWidth) {
      el.imageResolution.textContent = `${el.previewImage.naturalWidth} × ${el.previewImage.naturalHeight}`;
    }
  };
  el.previewImage.src = frame.dataUrl;

  // 当前帧老师口述字幕条
  const speech = String(frame.speechSegment || "").trim();
  if (isVideo && speech) {
    el.frameSpeechBar.classList.remove("hidden");
    el.frameSpeechText.textContent = speech;
  } else {
    el.frameSpeechBar.classList.add("hidden");
    el.frameSpeechText.textContent = "";
  }
}

/** 一键体验 v3 板书讲题三模态完整示例 */
async function loadDemoLecture() {
  setExtractProgress(false);
  el.transcriptDrawer.classList.add("hidden");
  let data = null;

  if (window.location.protocol !== "file:") {
    try {
      const resp = await fetch("/api/lecture/demo", { cache: "no-store" });
      if (resp.ok) data = await resp.json();
    } catch {
      data = null;
    }
  }
  if (!data) {
    data = {
      videoName: "高一数学期末_奇偶性函数最值.mp4（板书讲题示例）",
      duration: 173,
      notice:
        "当前为 v3 三模态板书讲题演示：完整呈现【题目注意点 + 逐步板书推导 + 黄色圈画/箭头 + 老师口述】。可切换到右侧「旁侧文档」查看实时讲义！",
      transcript: OFFLINE_LECTURE_FRAMES.map((f) => `[${f.timestampLabel}] ${f.speechSegment}`).join("\n"),
      frames: OFFLINE_LECTURE_FRAMES,
      attentionPoints: OFFLINE_LECTURE_POINTS,
    };
  }

  const loadedFrames = [];
  for (const f of data.frames) {
    loadedFrames.push({
      ...f,
      dataUrl: await fetchSvgAsDataUrl(f.fileName),
      mimeType: "image/svg+xml",
      enabled: true,
    });
  }

  state.mediaType = "video";
  state.isDemoLecture = true;
  state.sourceName = data.videoName;
  state.videoFile = null;
  state.videoDuration = data.duration || 173;
  state.frames = loadedFrames;
  state.activeFrameIndex = 0;
  state.points = normalizePoints(data.attentionPoints);
  state.transcript = data.transcript || "";
  el.transcriptInput.value = state.transcript;
  state.hoveredId = null;

  showCurrentFrameImage();
  setNotice(data.notice, "demo");
  renderAll();
  showToast("已加载 5 帧板书讲题三模态示例");
}

/** 兼容 v1：一键加载示例 PPT 单图 */
async function loadDemoSlide() {
  setExtractProgress(false);
  el.transcriptDrawer.classList.add("hidden");
  const dataUrl = await fetchSvgAsDataUrl("demo-slide.svg");
  state.mediaType = "image";
  state.isDemoLecture = false;
  state.sourceName = "demo-slide.svg（示例 PPT）";
  state.videoFile = null;
  state.videoDuration = 0;
  state.frames = [{ id: 1, timestamp: 0, timestampLabel: "", fileName: "demo-slide.svg", dataUrl, mimeType: "image/svg+xml", enabled: true, speechSegment: "" }];
  state.activeFrameIndex = 0;
  state.points = normalizePoints(
    OFFLINE_DEMO_SLIDE_ITEMS.map((item) => ({
      ...item,
      frameIndex: 0,
      timestamp: "",
      kind: item.id === 1 ? "problem" : item.id === 4 ? "speech" : "step",
      boardText: item.summary,
      drawnMark: "",
      speechNote: "",
    }))
  );
  state.transcript = "";
  state.hoveredId = null;
  showCurrentFrameImage();
  setNotice("当前为单图演示模式；推荐点右上角「体验板书讲题示例」体验 v3 完整多帧三模态效果。", "demo");
  renderAll();
}

/** 执行三模态跨帧融合分析（POST /api/analyze-lecture） */
async function runLectureAnalysis() {
  if (state.frames.length === 0) return;
  if (state.isDemoLecture) {
    await loadDemoLecture();
    return;
  }
  const activeFrames = state.frames.filter((f) => f.enabled);
  if (activeFrames.length === 0) {
    showToast("请至少保留 1 个关键帧");
    return;
  }

  setLoading(true, `正在融合分析 ${activeFrames.length} 帧板书、圈画与语音...`);
  try {
    if (window.location.protocol === "file:") {
      // 离线 fallback：保留真实时间戳与语音
      state.points = activeFrames.map((f, i) => ({
        id: i + 1,
        frameIndex: state.frames.indexOf(f),
        timestamp: f.timestampLabel,
        kind: i === 0 ? "problem" : "step",
        bbox: [0.06, 0.14, 0.94, 0.86],
        title: i === 0 ? "题目与初始板书" : `关键帧 #${i + 1} 推进`,
        boardText: "（离线模式无法调用 AI；运行 py server.py 并配置 .env 可开启真实 OCR 与圈画定位）",
        drawnMark: "",
        speechNote: f.speechSegment || "未导入本段字幕，可在「导入/编辑语音稿」中粘贴。",
        summary: f.speechSegment ? f.speechSegment.slice(0, 30) : `第 ${f.timestampLabel} 处关键帧`,
        enabled: true,
      }));
      setNotice("当前为离线模式：已保留真实关键帧和语音。运行 py server.py 并配置 .env 可启用真实 AI 分析。", "demo");
      return;
    }

    const payloadFrames = [];
    for (const f of activeFrames.slice(0, 6)) {
      const prepared = await prepareImageForApi(f.dataUrl, f.mimeType, 1100);
      payloadFrames.push({
        id: f.id,
        timestamp: f.timestamp,
        timestampLabel: f.timestampLabel,
        speechSegment: f.speechSegment || "",
        imageBase64: prepared.base64,
        mimeType: prepared.mimeType,
      });
    }

    const resp = await fetch("/api/analyze-lecture", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        videoName: state.sourceName,
        transcript: el.transcriptInput.value || state.transcript,
        isDemo: false,
        frames: payloadFrames,
      }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `分析失败（HTTP ${resp.status}）`);

    // 映射返回 frameIndex 到当前完整 state.frames 索引
    const mapped = (data.attentionPoints || []).map((p) => {
      const localIdx = Math.max(0, Math.min(activeFrames.length - 1, Number(p.frameIndex) || 0));
      const realIdx = state.frames.indexOf(activeFrames[localIdx]);
      return { ...p, frameIndex: realIdx >= 0 ? realIdx : 0 };
    });
    state.points = normalizePoints(mapped);

    if (data.mode === "live") {
      setModeBadge("live", `AI 模式 · ${data.provider} / ${data.model}`);
      setNotice(data.notice, "live");
    } else {
      setNotice(data.notice, "demo");
    }
    showToast(`分析完成，共 ${state.points.length} 个注意点`);
  } catch (err) {
    setNotice(err.message || "三模态分析失败", "error");
    showToast("分析失败");
  } finally {
    setLoading(false);
    renderAll();
  }
}

/** 处理本地视频抽帧 */
async function runBrowserVideoExtraction(file) {
  if (!window.FocusPinVideo) {
    showToast("抽帧模块未加载，请刷新页面");
    return;
  }
  const mode = el.extractModeSelect.value || "blackboard";
  const maxFrames = Number(el.maxFramesSelect.value) || 6;
  const threshold = Number(el.thresholdSelect.value) || 0.16;

  state.mediaType = "video";
  state.isDemoLecture = false;
  state.sourceName = file.name;
  state.videoFile = file;
  state.frames = [];
  state.points = [];
  state.activeFrameIndex = 0;

  el.dropzone.classList.add("hidden");
  el.stageToolbar.classList.remove("hidden");
  el.videoControls.classList.remove("hidden");
  el.imageName.textContent = file.name;
  setExtractProgress(true, 5, "正在读取视频并启动防遮挡抽帧...");
  setNotice("正在浏览器本地执行抽帧（视频不会上传到外部服务器）。", "live");

  try {
    const res = await window.FocusPinVideo.extractVideoKeyframes(
      file,
      { mode, maxFrames, threshold, minGapSec: 2.0, dedupDistance: 6 },
      (pct, text) => setExtractProgress(true, pct, text)
    );
    state.videoDuration = res.duration;
    state.frames = res.frames.map((f) => ({ ...f, enabled: true }));
    state.activeFrameIndex = 0;
    // 若用户已粘贴过字幕，抽帧后自动按时间轴对齐
    if (el.transcriptInput.value.trim()) {
      await alignSubtitlesFromInput(false);
    }
    setExtractProgress(false);
    showCurrentFrameImage();
    renderAll();
    showToast(`已抽取 ${state.frames.length} 个稳定关键帧`);
    await runLectureAnalysis();
  } catch (err) {
    setExtractProgress(false);
    setNotice(err.message || "视频抽帧失败", "error");
    showToast("视频抽帧失败");
  }
}

/** 处理单张图片上传 */
async function handleImageFile(file) {
  const dataUrl = await readFileAsDataUrl(file);
  state.mediaType = "image";
  state.isDemoLecture = false;
  state.sourceName = file.name || "pasted-image.png";
  state.videoFile = null;
  state.videoDuration = 0;
  state.frames = [{ id: 1, timestamp: 0, timestampLabel: "", fileName: state.sourceName, dataUrl, mimeType: file.type || "image/png", enabled: true, speechSegment: "" }];
  state.activeFrameIndex = 0;
  state.points = [];
  showCurrentFrameImage();
  renderAll();
  setLoading(true, "正在分析图片关键信息...");
  try {
    if (window.location.protocol === "file:") {
      state.points = normalizePoints(
        OFFLINE_DEMO_SLIDE_ITEMS.map((i) => ({ ...i, frameIndex: 0, kind: i.id === 1 ? "problem" : "step", boardText: i.summary }))
      );
      setNotice("离线演示模式：运行 py server.py 并配置 .env 可启用真实 AI 识别。", "demo");
      return;
    }
    const prepared = await prepareImageForApi(dataUrl, file.type || "image/png", 1400);
    const resp = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ imageBase64: prepared.base64, mimeType: prepared.mimeType, fileName: state.sourceName }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `分析失败（HTTP ${resp.status}）`);
    state.points = normalizePoints(
      (data.items || []).map((it) => ({
        ...it,
        frameIndex: 0,
        timestamp: "",
        kind: it.id === 1 ? "problem" : "step",
        boardText: it.summary,
      }))
    );
    setNotice(data.notice, data.mode === "live" ? "live" : "demo");
  } catch (err) {
    setNotice(err.message || "识别失败", "error");
  } finally {
    setLoading(false);
    renderAll();
  }
}

async function handleUploadedFile(file) {
  if (!file) return;
  if (file.type.startsWith("video/") || /\.(mp4|webm|mov|mkv|m4v)$/i.test(file.name)) {
    await runBrowserVideoExtraction(file);
  } else if (file.type.startsWith("image/") || /\.(png|jpe?g|webp|gif|svg)$/i.test(file.name)) {
    await handleImageFile(file);
  } else {
    showToast("请上传有效的视频或图片文件");
  }
}

/** 按时间轴对齐字幕/语音稿到关键帧 */
async function alignSubtitlesFromInput(notify = true) {
  const raw = el.transcriptInput.value.trim();
  state.transcript = raw;
  if (!raw || state.frames.length === 0) {
    if (notify) showToast("请先上传视频并填入语音稿/字幕");
    return;
  }

  let segCount = 0;
  if (window.location.protocol !== "file:") {
    try {
      const resp = await fetch("/api/parse-subtitles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subtitleText: raw,
          frames: state.frames.map((f) => ({
            id: f.id,
            timestamp: f.timestamp,
            startSec: f.startSec,
            endSec: f.endSec,
          })),
        }),
      });
      if (resp.ok) {
        const data = await resp.json();
        segCount = data.segmentCount || 0;
        data.frames.forEach((af, i) => {
          if (state.frames[i]) state.frames[i].speechSegment = af.speechSegment || "";
        });
      }
    } catch {
      // 回退到前端纯 JS 解析
    }
  }

  if (segCount === 0 && window.FocusPinVideo) {
    const segs = window.FocusPinVideo.parseSubtitleText(raw);
    segCount = segs.length;
    window.FocusPinVideo.alignSubtitlesToFrames(segs, state.frames, state.videoDuration);
  }

  showCurrentFrameImage();
  renderAll();
  if (notify) showToast(`已对齐 ${segCount} 条语音字幕到 ${state.frames.length} 帧`);
}

function selectFrame(idx) {
  if (idx < 0 || idx >= state.frames.length) return;
  state.activeFrameIndex = idx;
  state.hoveredId = null;
  showCurrentFrameImage();
  renderAll();
}

function toggleFrameEnabled(idx) {
  if (!state.frames[idx]) return;
  state.frames[idx].enabled = !state.frames[idx].enabled;
  renderAll();
}

function togglePoint(id) {
  const target = state.points.find((p) => p.id === id);
  if (!target) return;
  target.enabled = !target.enabled;
  renderAll();
}

function restoreAll() {
  state.frames.forEach((f) => { f.enabled = true; });
  state.points.forEach((p) => { p.enabled = true; });
  renderAll();
  showToast("已恢复全部关键帧与注意点");
}

function setHover(id) {
  state.hoveredId = id;
  document.querySelectorAll(".pin-box").forEach((n) => {
    n.classList.toggle("is-hovered", Number(n.dataset.id) === id);
  });
  document.querySelectorAll(".summary-card").forEach((n) => {
    n.classList.toggle("is-hovered", Number(n.dataset.id) === id);
  });
}

function renderTimeline() {
  if (state.mediaType !== "video") {
    el.timelineBar.classList.add("hidden");
    return;
  }
  el.timelineBar.classList.remove("hidden");
  const kept = state.frames.filter((f) => f.enabled).length;
  const dur = window.FocusPinVideo ? window.FocusPinVideo.formatTimestamp(state.videoDuration) : "";
  el.timelineMeta.textContent = `保留 ${kept} / ${state.frames.length} 帧${dur ? ` · 时长 ${dur}` : ""}`;

  el.timelineList.innerHTML = "";
  state.frames.forEach((frame, idx) => {
    const card = document.createElement("div");
    card.className = "frame-thumb";
    if (idx === state.activeFrameIndex) card.classList.add("is-active");
    if (!frame.enabled) card.classList.add("is-disabled");

    const wrap = document.createElement("div");
    wrap.className = "thumb-img-wrap";
    const img = document.createElement("img");
    img.src = frame.dataUrl;
    img.alt = `关键帧 ${frame.timestampLabel}`;
    const timeTag = document.createElement("span");
    timeTag.className = "thumb-time";
    timeTag.textContent = frame.timestampLabel || `#${frame.id}`;
    const check = document.createElement("input");
    check.type = "checkbox";
    check.className = "thumb-check";
    check.checked = frame.enabled;
    check.title = frame.enabled ? "取消该帧" : "恢复该帧";
    check.addEventListener("click", (ev) => {
      ev.stopPropagation();
      toggleFrameEnabled(idx);
    });
    wrap.appendChild(img);
    wrap.appendChild(timeTag);
    wrap.appendChild(check);

    const footer = document.createElement("div");
    footer.className = "thumb-footer";
    const ptsInFrame = state.points.filter((p) => p.frameIndex === idx);
    const activePts = ptsInFrame.filter((p) => p.enabled).length;
    footer.innerHTML = `<span>帧 #${frame.id}</span><span class="thumb-count">${ptsInFrame.length ? `${activePts}/${ptsInFrame.length} 点` : "待分析"}</span>`;

    card.appendChild(wrap);
    card.appendChild(footer);
    card.addEventListener("click", () => selectFrame(idx));
    el.timelineList.appendChild(card);
  });
}

function renderAnnotations() {
  el.annotationLayer.classList.toggle("hide-disabled", state.hideDisabled);
  el.annotationLayer.innerHTML = "";
  const activeFrame = getActiveFrame();
  if (!activeFrame) return;

  const framePoints = state.points.filter((p) => p.frameIndex === state.activeFrameIndex);
  framePoints.forEach((p) => {
    const [x1, y1, x2, y2] = p.bbox;
    const box = document.createElement("div");
    box.className = `pin-box kind-${p.kind}`;
    if (!p.enabled || !activeFrame.enabled) box.classList.add("is-disabled");
    if (state.hoveredId === p.id) box.classList.add("is-hovered");
    if (y1 < 0.05 || x1 < 0.03) box.classList.add("pin-dot-inside");
    box.dataset.id = String(p.id);
    box.style.left = `${x1 * 100}%`;
    box.style.top = `${y1 * 100}%`;
    box.style.width = `${Math.max(0.01, x2 - x1) * 100}%`;
    box.style.height = `${Math.max(0.01, y2 - y1) * 100}%`;
    box.title = p.enabled ? `点击取消：${p.title}` : `点击恢复：${p.title}`;

    const dot = document.createElement("span");
    dot.className = "pin-dot";
    dot.textContent = String(p.id);
    const tip = document.createElement("span");
    tip.className = "pin-tooltip";
    tip.textContent = `[${KIND_LABELS[p.kind] || "重点"}] ${p.title}`;

    box.appendChild(dot);
    box.appendChild(tip);
    box.addEventListener("click", (ev) => {
      ev.stopPropagation();
      togglePoint(p.id);
    });
    box.addEventListener("mouseenter", () => setHover(p.id));
    box.addEventListener("mouseleave", () => setHover(null));
    el.annotationLayer.appendChild(box);
  });
}

function renderPointsList() {
  const total = state.points.length;
  const active = state.points.filter(isPointActive).length;
  el.activeCount.textContent = `${active} / ${total}`;
  el.restoreAllBtn.classList.toggle("hidden", total === 0 || active === total);

  el.summaryList.innerHTML = "";
  const list = state.pointScope === "frame"
    ? state.points.filter((p) => p.frameIndex === state.activeFrameIndex)
    : state.points;

  if (list.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-summary";
    empty.textContent = state.isAnalyzing
      ? "正在执行三模态分析..."
      : "暂无注意点。点击「体验板书讲题示例」或上传视频/图片即可生成。";
    el.summaryList.appendChild(empty);
    return;
  }

  list.forEach((p) => {
    const frameActive = !state.frames[p.frameIndex] || state.frames[p.frameIndex].enabled;
    const card = document.createElement("article");
    card.className = `summary-card kind-${p.kind}`;
    if (!p.enabled || !frameActive) card.classList.add("is-disabled");
    if (state.hoveredId === p.id) card.classList.add("is-hovered");
    card.dataset.id = String(p.id);

    const idxEl = document.createElement("div");
    idxEl.className = "card-index";
    idxEl.textContent = String(p.id);

    const body = document.createElement("div");
    body.className = "card-body";

    const top = document.createElement("div");
    top.className = "card-top";
    const titleRow = document.createElement("div");
    titleRow.className = "card-title-row";
    titleRow.innerHTML = `<span class="kind-badge">${KIND_LABELS[p.kind] || "重点"}</span><span class="card-title">${escapeHtml(p.title)}</span>`;

    const metaRight = document.createElement("div");
    metaRight.className = "card-meta-right";
    if (p.timestamp) {
      const tsBtn = document.createElement("span");
      tsBtn.className = "ts-pill";
      tsBtn.textContent = p.timestamp;
      tsBtn.title = "跳转到该关键帧";
      tsBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        selectFrame(p.frameIndex);
      });
      metaRight.appendChild(tsBtn);
    }
    const status = document.createElement("span");
    status.className = "card-status";
    status.textContent = !frameActive ? "帧已取消" : p.enabled ? "保留" : "已取消";
    metaRight.appendChild(status);

    top.appendChild(titleRow);
    top.appendChild(metaRight);
    body.appendChild(top);

    if (p.boardText) {
      const row = document.createElement("div");
      row.className = "card-detail-row is-board";
      row.innerHTML = `<strong>板书：</strong>${escapeHtml(p.boardText)}`;
      body.appendChild(row);
    }
    if (p.drawnMark) {
      const row = document.createElement("div");
      row.className = "card-detail-row is-mark";
      row.innerHTML = `<strong>圈画：</strong>${escapeHtml(p.drawnMark)}`;
      body.appendChild(row);
    }
    if (p.speechNote) {
      const row = document.createElement("div");
      row.className = "card-detail-row is-speech";
      row.innerHTML = `<strong>口述：</strong>${escapeHtml(p.speechNote)}`;
      body.appendChild(row);
    }
    if (!p.boardText && !p.drawnMark && !p.speechNote && p.summary) {
      const row = document.createElement("div");
      row.className = "card-detail-row";
      row.textContent = p.summary;
      body.appendChild(row);
    }

    card.appendChild(idxEl);
    card.appendChild(body);
    card.addEventListener("click", () => {
      if (state.activeFrameIndex !== p.frameIndex) {
        selectFrame(p.frameIndex);
      } else {
        togglePoint(p.id);
      }
    });
    // 双击卡片直接切换取消/恢复（跨帧也无需先跳转）
    card.addEventListener("dblclick", (ev) => {
      ev.stopPropagation();
      togglePoint(p.id);
    });
    card.addEventListener("mouseenter", () => setHover(p.id));
    card.addEventListener("mouseleave", () => setHover(null));

    el.summaryList.appendChild(card);
  });
}

function buildMarkdown() {
  const activePoints = state.points.filter(isPointActive);
  if (state.points.length === 0) return "";
  const title = state.sourceName || "focus-pin 讲义总结";
  if (activePoints.length === 0) {
    return `# ${title}\n\n> 当前未保留任何注意点，请恢复后自动同步。\n`;
  }

  const problems = activePoints.filter((p) => p.kind === "problem");
  const steps = activePoints.filter((p) => p.kind === "step");
  const marks = activePoints.filter((p) => p.kind === "mark" || p.kind === "speech");

  const lines = [
    `# ${title}`,
    "",
    `> 共保留 **${activePoints.length} / ${state.points.length}** 个注意点（板书 · 圈画 · 语音三模态汇总）`,
    "",
  ];

  if (problems.length) {
    lines.push("## 一、题目与求解目标", "");
    problems.forEach((p) => {
      lines.push(`- ${p.timestamp ? `\`[${p.timestamp}]\` ` : ""}**${p.title}**`);
      if (p.boardText) lines.push(`  - 板书：\`${p.boardText}\``);
      if (p.drawnMark) lines.push(`  - 圈画：${p.drawnMark}`);
      if (p.speechNote) lines.push(`  - 口述：${p.speechNote}`);
    });
    lines.push("");
  }

  if (steps.length) {
    lines.push("## 二、逐步板书与语音推导", "");
    steps.forEach((p) => {
      lines.push(`### ${p.timestamp ? `[${p.timestamp}] ` : ""}${p.title}`);
      if (p.boardText) lines.push(`- **板书**：\`${p.boardText}\``);
      if (p.drawnMark) lines.push(`- **标记**：${p.drawnMark}`);
      if (p.speechNote) lines.push(`- **口述**：${p.speechNote}`);
      lines.push("");
    });
  }

  if (marks.length) {
    lines.push("## 三、圈画重点与通法口诀", "");
    marks.forEach((p) => {
      lines.push(`- ${p.timestamp ? `\`[${p.timestamp}]\` ` : ""}**[${KIND_LABELS[p.kind]}] ${p.title}**`);
      if (p.boardText) lines.push(`  - 内容：\`${p.boardText}\``);
      if (p.drawnMark) lines.push(`  - 圈画：${p.drawnMark}`);
      if (p.speechNote) lines.push(`  - 口诀/口述：${p.speechNote}`);
    });
    lines.push("");
  }

  return lines.join("\n").trimEnd() + "\n";
}

function renderRichDoc() {
  const activePoints = state.points.filter(isPointActive);
  if (activePoints.length === 0) {
    el.docRichPreview.innerHTML = `<p class="doc-empty">尚无保留内容。加载示例或分析视频后，旁侧讲义会实时排版显示在这里。</p>`;
    return;
  }

  const sectionHtml = (heading, items) => {
    if (!items.length) return "";
    const cards = items
      .map(
        (p) => `
      <div class="doc-item">
        <div class="doc-item-title">${p.timestamp ? `<span class="ts-pill">${escapeHtml(p.timestamp)}</span> ` : ""}${escapeHtml(p.title)}</div>
        ${p.boardText ? `<div class="doc-item-line"><strong>板书：</strong><span class="doc-formula">${escapeHtml(p.boardText)}</span></div>` : ""}
        ${p.drawnMark ? `<div class="doc-item-line"><strong>圈画：</strong>${escapeHtml(p.drawnMark)}</div>` : ""}
        ${p.speechNote ? `<div class="doc-item-line"><strong>口述：</strong>${escapeHtml(p.speechNote)}</div>` : ""}
      </div>`
      )
      .join("");
    return `<div class="doc-section"><h4>${heading}</h4>${cards}</div>`;
  };

  const problems = activePoints.filter((p) => p.kind === "problem");
  const steps = activePoints.filter((p) => p.kind === "step");
  const marks = activePoints.filter((p) => p.kind === "mark" || p.kind === "speech");

  el.docRichPreview.innerHTML = `
    <div class="doc-header-block">
      <h3>${escapeHtml(state.sourceName || "focus-pin 讲义")}</h3>
      <div class="doc-header-meta">已保留 ${activePoints.length} / ${state.points.length} 个渐进注意点 · 取消/恢复左侧任意标注本讲义会实时同步</div>
    </div>
    ${sectionHtml("一、题目与求解目标", problems)}
    ${sectionHtml("二、逐步板书与语音推导", steps)}
    ${sectionHtml("三、圈画重点与通法口诀", marks)}
  `;
}

function renderDocument() {
  const md = buildMarkdown();
  el.markdownOutput.value = md;
  const hasContent = Boolean(md.trim());
  el.copyMdBtn.disabled = !hasContent;
  el.downloadMdBtn.disabled = !hasContent;
  renderRichDoc();
}

function renderAll() {
  renderTimeline();
  renderAnnotations();
  renderPointsList();
  renderDocument();
}

function switchTab(tab) {
  state.activeTab = tab;
  el.tabPointsBtn.classList.toggle("is-active", tab === "points");
  el.tabDocBtn.classList.toggle("is-active", tab === "doc");
  el.pointsPane.classList.toggle("hidden", tab !== "points");
  el.docPane.classList.toggle("hidden", tab !== "doc");
}

function switchDocView(view) {
  state.docView = view;
  el.docViewRichBtn.classList.toggle("is-active", view === "rich");
  el.docViewMdBtn.classList.toggle("is-active", view === "md");
  el.docRichPreview.classList.toggle("hidden", view !== "rich");
  el.markdownOutput.classList.toggle("hidden", view !== "md");
}

async function copyMarkdown() {
  const text = el.markdownOutput.value;
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    showToast("已复制讲义 Markdown");
  } catch {
    el.markdownOutput.select();
    document.execCommand("copy");
    showToast("已复制讲义 Markdown");
  }
}

function downloadMarkdown() {
  const text = el.markdownOutput.value;
  if (!text) return;
  const baseName = (state.sourceName || "focus-pin-notes")
    .replace(/（.*?）/g, "")
    .replace(/\.[^/.]+$/, "")
    .trim();
  const fileName = `${baseName || "focus-pin"}-handout.md`;
  const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
  showToast(`已导出 ${fileName}`);
}

function bindEvents() {
  const triggerUpload = () => el.fileInput.click();
  el.uploadBtn.addEventListener("click", triggerUpload);
  el.changeImageBtn.addEventListener("click", triggerUpload);
  el.dropzoneUploadBtn.addEventListener("click", (ev) => { ev.stopPropagation(); triggerUpload(); });

  el.tryLectureBtn.addEventListener("click", loadDemoLecture);
  el.dropzoneLectureBtn.addEventListener("click", (ev) => { ev.stopPropagation(); loadDemoLecture(); });

  el.tryDemoBtn.addEventListener("click", loadDemoSlide);
  el.dropzoneDemoBtn.addEventListener("click", (ev) => { ev.stopPropagation(); loadDemoSlide(); });

  el.reextractBtn.addEventListener("click", () => { if (state.videoFile) runBrowserVideoExtraction(state.videoFile); });
  el.analyzeLectureBtn.addEventListener("click", runLectureAnalysis);

  el.toggleTranscriptBtn.addEventListener("click", () => el.transcriptDrawer.classList.toggle("hidden"));
  el.closeTranscriptBtn.addEventListener("click", () => el.transcriptDrawer.classList.add("hidden"));
  el.importSrtBtn.addEventListener("click", () => el.srtFileInput.click());
  el.srtFileInput.addEventListener("change", async () => {
    const file = el.srtFileInput.files && el.srtFileInput.files[0];
    if (!file) return;
    el.transcriptInput.value = await readFileAsText(file);
    await alignSubtitlesFromInput(true);
    el.srtFileInput.value = "";
  });
  el.alignSpeechBtn.addEventListener("click", () => alignSubtitlesFromInput(true));

  el.hideDisabledToggle.addEventListener("change", () => {
    state.hideDisabled = el.hideDisabledToggle.checked;
    renderAnnotations();
  });

  el.tabPointsBtn.addEventListener("click", () => switchTab("points"));
  el.tabDocBtn.addEventListener("click", () => switchTab("doc"));
  el.scopeAllBtn.addEventListener("click", () => {
    state.pointScope = "all";
    el.scopeAllBtn.classList.add("is-active");
    el.scopeFrameBtn.classList.remove("is-active");
    renderPointsList();
  });
  el.scopeFrameBtn.addEventListener("click", () => {
    state.pointScope = "frame";
    el.scopeFrameBtn.classList.add("is-active");
    el.scopeAllBtn.classList.remove("is-active");
    renderPointsList();
  });
  el.docViewRichBtn.addEventListener("click", () => switchDocView("rich"));
  el.docViewMdBtn.addEventListener("click", () => switchDocView("md"));
  el.restoreAllBtn.addEventListener("click", restoreAll);
  el.copyMdBtn.addEventListener("click", copyMarkdown);
  el.downloadMdBtn.addEventListener("click", downloadMarkdown);

  el.fileInput.addEventListener("change", () => {
    const file = el.fileInput.files && el.fileInput.files[0];
    if (file) handleUploadedFile(file);
    el.fileInput.value = "";
  });

  el.dropzone.addEventListener("click", triggerUpload);
  ["dragenter", "dragover"].forEach((evt) => {
    el.dropzone.addEventListener(evt, (ev) => { ev.preventDefault(); el.dropzone.classList.add("is-dragover"); });
  });
  ["dragleave", "drop"].forEach((evt) => {
    el.dropzone.addEventListener(evt, (ev) => { ev.preventDefault(); el.dropzone.classList.remove("is-dragover"); });
  });
  el.dropzone.addEventListener("drop", (ev) => {
    const file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
    if (file) handleUploadedFile(file);
  });

  window.addEventListener("paste", (ev) => {
    const items = ev.clipboardData && ev.clipboardData.items;
    if (!items) return;
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) handleImageFile(file);
        break;
      }
    }
  });
}

bindEvents();
fetchStatus();
renderAll();
