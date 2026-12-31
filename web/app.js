/**
 * focus-pin 前端主逻辑（原生 JS，无构建依赖）
 *
 * 核心流程：
 * 1. 支持点击上传、拖拽、Ctrl+V 粘贴截图，或一键加载内置示例图
 * 2. 调用后端 /api/analyze 获取关键信息标注；若未启动后端则自动回退到离线演示数据
 * 3. 基于归一化坐标 [x1, y1, x2, y2] 叠加微圆点与极淡高亮框
 * 4. 点击图片标注或右侧卡片，同步「取消 / 恢复」并实时更新 Markdown 导出内容
 */

"use strict";

// 离线兜底演示数据（当用户直接双击打开 web/index.html 时也能完整体验）
const OFFLINE_DEMO_SLIDE_ITEMS = [
  {
    id: 1,
    bbox: [0.05, 0.06, 0.95, 0.21],
    title: "核心标题与目标",
    summary: "定义基于视觉注意力的图片关键信息标注系统核心目标。",
  },
  {
    id: 2,
    bbox: [0.05, 0.26, 0.56, 0.68],
    title: "三步处理流水线",
    summary: "展示图片输入、视觉模型定位与交互式总结的完整链路。",
  },
  {
    id: 3,
    bbox: [0.60, 0.26, 0.95, 0.68],
    title: "核心设计指标",
    summary: "列出归一化坐标、零构建前端与演示回退等工程特性。",
  },
  {
    id: 4,
    bbox: [0.05, 0.74, 0.95, 0.92],
    title: "版本演进结论",
    summary: "单图版本开箱即用，后续将扩展视频关键帧自动抽取。",
  },
];

const OFFLINE_DEMO_GENERIC_ITEMS = [
  {
    id: 1,
    bbox: [0.06, 0.06, 0.94, 0.20],
    title: "顶部标题区域",
    summary: "演示模式占位标注：通常用于展示页面主题或核心标题。",
  },
  {
    id: 2,
    bbox: [0.06, 0.25, 0.58, 0.70],
    title: "左侧核心内容",
    summary: "演示模式占位标注：常为主要图表、代码或说明文字区域。",
  },
  {
    id: 3,
    bbox: [0.62, 0.25, 0.94, 0.70],
    title: "右侧辅助信息",
    summary: "演示模式占位标注：常用于展示关键指标、侧栏或参数列表。",
  },
  {
    id: 4,
    bbox: [0.06, 0.75, 0.94, 0.93],
    title: "底部结论区域",
    summary: "演示模式占位标注：常用于呈现总结观点或后续行动项。",
  },
];

// 全局前端状态
const state = {
  imageName: "",
  imageDataUrl: "",
  imageMimeType: "image/png",
  isDemoImage: false,
  mode: "demo", // demo | live | offline
  notice: "",
  noticeType: "demo", // demo | live | error
  items: [], // { id, bbox, title, summary, enabled }
  hoveredId: null,
  hideDisabled: false,
  isAnalyzing: false,
};

// 缓存 DOM 节点
const el = {
  modeBadge: document.getElementById("modeBadge"),
  tryDemoBtn: document.getElementById("tryDemoBtn"),
  uploadBtn: document.getElementById("uploadBtn"),
  stageToolbar: document.getElementById("stageToolbar"),
  imageName: document.getElementById("imageName"),
  imageResolution: document.getElementById("imageResolution"),
  hideDisabledToggle: document.getElementById("hideDisabledToggle"),
  reanalyzeBtn: document.getElementById("reanalyzeBtn"),
  changeImageBtn: document.getElementById("changeImageBtn"),
  dropzone: document.getElementById("dropzone"),
  dropzoneUploadBtn: document.getElementById("dropzoneUploadBtn"),
  dropzoneDemoBtn: document.getElementById("dropzoneDemoBtn"),
  canvasArea: document.getElementById("canvasArea"),
  previewImage: document.getElementById("previewImage"),
  annotationLayer: document.getElementById("annotationLayer"),
  loadingOverlay: document.getElementById("loadingOverlay"),
  noticeBanner: document.getElementById("noticeBanner"),
  activeCount: document.getElementById("activeCount"),
  restoreAllBtn: document.getElementById("restoreAllBtn"),
  summaryList: document.getElementById("summaryList"),
  markdownOutput: document.getElementById("markdownOutput"),
  copyMdBtn: document.getElementById("copyMdBtn"),
  downloadMdBtn: document.getElementById("downloadMdBtn"),
  fileInput: document.getElementById("fileInput"),
  toast: document.getElementById("toast"),
};

let toastTimer = null;

function showToast(message) {
  el.toast.textContent = message;
  el.toast.classList.add("is-visible");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.toast.classList.remove("is-visible");
  }, 2200);
}

function setModeBadge(mode, label) {
  el.modeBadge.textContent = label;
  el.modeBadge.classList.remove("is-demo", "is-live");
  el.modeBadge.classList.add(mode === "live" ? "is-live" : "is-demo");
}

function setNotice(text, type = "demo") {
  state.notice = text;
  state.noticeType = type;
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

function setLoading(loading) {
  state.isAnalyzing = loading;
  el.loadingOverlay.classList.toggle("hidden", !loading);
  el.reanalyzeBtn.disabled = loading;
}

/** 启动时探测后端状态，判断是演示模式还是真实 AI 模式 */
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

/** 将 File 读取为 DataURL */
function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取图片失败"));
    reader.readAsDataURL(file);
  });
}

/**
 * 预处理图片后再发给视觉模型 API：
 * 1. 将 SVG（如内置示例图）光栅化为 PNG，因为 OpenAI / Gemini 不直接支持 SVG
 * 2. 将超大图片等比缩放至最长边不超过 1600px，加快识别并节省 Token
 */
function prepareImageForApi(dataUrl, mimeType) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const maxDim = 1600;
      const srcW = img.naturalWidth || 1200;
      const srcH = img.naturalHeight || 750;
      const scale = Math.min(1, maxDim / Math.max(srcW, srcH));
      const needsResize = scale < 1;
      const isSvg = mimeType === "image/svg+xml" || dataUrl.startsWith("data:image/svg+xml");

      // 非 SVG 且尺寸合适时直接复用原始数据
      if (!isSvg && !needsResize) {
        const parts = dataUrl.split(",");
        resolve({
          base64: parts[1] || "",
          mimeType: mimeType || "image/png",
        });
        return;
      }

      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(srcW * scale));
      canvas.height = Math.max(1, Math.round(srcH * scale));
      const ctx = canvas.getContext("2d");
      // 填白底，避免透明 SVG / PNG 转 JPEG 时变黑
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

      const outMime = isSvg ? "image/png" : "image/jpeg";
      const outDataUrl = canvas.toDataURL(outMime, 0.88);
      resolve({
        base64: (outDataUrl.split(",")[1] || ""),
        mimeType: outMime,
      });
    };
    img.onerror = () => reject(new Error("图片解析失败，请更换其他图片格式。"));
    img.src = dataUrl;
  });
}

/** 展示图片区域并开始识别 */
function showImageStage(name, dataUrl) {
  el.dropzone.classList.add("hidden");
  el.stageToolbar.classList.remove("hidden");
  el.canvasArea.classList.remove("hidden");
  el.imageName.textContent = name;
  el.imageResolution.textContent = "";

  el.previewImage.onload = () => {
    if (el.previewImage.naturalWidth && el.previewImage.naturalHeight) {
      el.imageResolution.textContent = `${el.previewImage.naturalWidth} × ${el.previewImage.naturalHeight}`;
    }
  };
  el.previewImage.src = dataUrl;
}

/** 统一应用分析结果到前端状态并刷新所有视图 */
function applyAnalysisResult(result) {
  const rawItems = Array.isArray(result.items) ? result.items : [];
  state.items = rawItems.map((item, idx) => ({
    id: item.id ?? idx + 1,
    bbox: Array.isArray(item.bbox) && item.bbox.length === 4 ? item.bbox : [0.1, 0.1, 0.9, 0.9],
    title: String(item.title || `关键区域${idx + 1}`),
    summary: String(item.summary || ""),
    enabled: true,
  }));
  state.mode = result.mode || "demo";
  state.hoveredId = null;

  if (result.mode === "live") {
    setModeBadge("live", `AI 模式 · ${result.provider} / ${result.model}`);
    setNotice(result.notice || "已完成视觉定位识别。", "live");
  } else {
    setNotice(
      result.notice ||
        "当前为演示模式（未检测到 API Key），展示内置示例标注；在 .env 中配置 API Key 即可启用真实 AI 识别。",
      "demo"
    );
  }
  renderAll();
}

/** 请求后端 /api/analyze；若后端不可用（如 file:// 打开）则自动回退到离线演示数据 */
async function analyzeCurrentImage() {
  if (!state.imageDataUrl) return;
  setLoading(true);
  state.items = [];
  renderAll();

  const useOfflineFallback = () => {
    const items = state.isDemoImage ? OFFLINE_DEMO_SLIDE_ITEMS : OFFLINE_DEMO_GENERIC_ITEMS;
    applyAnalysisResult({
      mode: "demo",
      provider: "offline-demo",
      model: "built-in-demo",
      notice:
        "当前为离线演示模式（未连接本地后端），展示内置示例标注。在 focus-pin 目录运行 python server.py 并配置 .env 可启用真实 AI 识别。",
      items,
    });
  };

  if (window.location.protocol === "file:") {
    useOfflineFallback();
    setLoading(false);
    return;
  }

  try {
    const prepared = await prepareImageForApi(state.imageDataUrl, state.imageMimeType);
    const resp = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        imageBase64: prepared.base64,
        mimeType: prepared.mimeType,
        fileName: state.imageName,
        isDemoImage: state.isDemoImage,
      }),
    });

    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `分析失败（HTTP ${resp.status}）`);
    }
    applyAnalysisResult(data);
  } catch (err) {
    // 若是后端未启动或网络断开，平滑降级为离线演示模式；若为 API 返回的明确错误，则展示错误提示
    if (err instanceof TypeError) {
      useOfflineFallback();
    } else {
      setNotice(err.message || "识别失败，请稍后重试。", "error");
      showToast("识别失败");
    }
  } finally {
    setLoading(false);
  }
}

/** 处理用户上传的本地图片文件 */
async function handleImageFile(file) {
  if (!file || !file.type.startsWith("image/")) {
    showToast("请选择有效的图片文件（PNG / JPG / WebP 等）");
    return;
  }
  try {
    const dataUrl = await readFileAsDataUrl(file);
    state.imageName = file.name || "pasted-image.png";
    state.imageDataUrl = dataUrl;
    state.imageMimeType = file.type || "image/png";
    state.isDemoImage = false;
    showImageStage(state.imageName, dataUrl);
    await analyzeCurrentImage();
  } catch (err) {
    showToast(err.message || "读取图片失败");
  }
}

/** 一键加载内置示例 PPT 图片 */
async function loadDemoSlide() {
  state.imageName = "demo-slide.svg（内置示例）";
  state.imageMimeType = "image/svg+xml";
  state.isDemoImage = true;

  if (window.location.protocol === "file:") {
    state.imageDataUrl = "demo-slide.svg";
    showImageStage(state.imageName, "demo-slide.svg");
    await analyzeCurrentImage();
    return;
  }

  try {
    const resp = await fetch("demo-slide.svg");
    if (!resp.ok) throw new Error("示例图加载失败");
    const svgText = await resp.text();
    const dataUrl = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgText)}`;
    state.imageDataUrl = dataUrl;
    showImageStage(state.imageName, dataUrl);
    await analyzeCurrentImage();
  } catch {
    state.imageDataUrl = "demo-slide.svg";
    showImageStage(state.imageName, "demo-slide.svg");
    await analyzeCurrentImage();
  }
}

/** 切换某条关键信息的「保留 / 取消」状态 */
function toggleItem(id) {
  const target = state.items.find((item) => item.id === id);
  if (!target) return;
  target.enabled = !target.enabled;
  renderAll();
}

/** 恢复所有被取消的关键信息 */
function restoreAllItems() {
  state.items.forEach((item) => {
    item.enabled = true;
  });
  renderAll();
  showToast("已恢复全部关键信息");
}

/** 联动高亮（不重渲染整棵 DOM，避免闪烁） */
function setHover(id) {
  state.hoveredId = id;
  document.querySelectorAll(".pin-box").forEach((node) => {
    node.classList.toggle("is-hovered", Number(node.dataset.id) === id);
  });
  document.querySelectorAll(".summary-card").forEach((node) => {
    node.classList.toggle("is-hovered", Number(node.dataset.id) === id);
  });
}

/** 渲染图片上的微圆点编号与极淡高亮框 */
function renderAnnotations() {
  el.annotationLayer.classList.toggle("hide-disabled", state.hideDisabled);
  el.annotationLayer.innerHTML = "";

  state.items.forEach((item) => {
    const [x1, y1, x2, y2] = item.bbox;
    const box = document.createElement("div");
    box.className = "pin-box";
    if (!item.enabled) box.classList.add("is-disabled");
    if (state.hoveredId === item.id) box.classList.add("is-hovered");
    // 框非常贴近图片上/左边缘时，把圆点编号收到框内防止被裁剪
    if (y1 < 0.05 || x1 < 0.03) box.classList.add("pin-dot-inside");

    box.dataset.id = String(item.id);
    box.style.left = `${x1 * 100}%`;
    box.style.top = `${y1 * 100}%`;
    box.style.width = `${Math.max(0.01, x2 - x1) * 100}%`;
    box.style.height = `${Math.max(0.01, y2 - y1) * 100}%`;
    box.title = item.enabled ? `点击取消：${item.title}` : `点击恢复：${item.title}`;

    const dot = document.createElement("span");
    dot.className = "pin-dot";
    dot.textContent = String(item.id);

    const tooltip = document.createElement("span");
    tooltip.className = "pin-tooltip";
    tooltip.textContent = item.title;

    box.appendChild(dot);
    box.appendChild(tooltip);

    box.addEventListener("click", (ev) => {
      ev.stopPropagation();
      toggleItem(item.id);
    });
    box.addEventListener("mouseenter", () => setHover(item.id));
    box.addEventListener("mouseleave", () => setHover(null));

    el.annotationLayer.appendChild(box);
  });
}

/** 渲染右侧关键信息总结卡片列表 */
function renderSummaryList() {
  const total = state.items.length;
  const active = state.items.filter((item) => item.enabled).length;
  el.activeCount.textContent = `${active} / ${total}`;
  el.restoreAllBtn.classList.toggle("hidden", total === 0 || active === total);

  el.summaryList.innerHTML = "";
  if (total === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-summary";
    empty.textContent = state.isAnalyzing
      ? "正在识别图片关键信息，请稍候..."
      : "上传图片或点击「体验示例图」，AI 标注的 3–5 条关键信息会显示在这里。";
    el.summaryList.appendChild(empty);
    return;
  }

  state.items.forEach((item) => {
    const card = document.createElement("article");
    card.className = "summary-card";
    if (!item.enabled) card.classList.add("is-disabled");
    if (state.hoveredId === item.id) card.classList.add("is-hovered");
    card.dataset.id = String(item.id);
    card.title = item.enabled ? "点击取消该条关键信息" : "点击恢复该条关键信息";

    const index = document.createElement("div");
    index.className = "card-index";
    index.textContent = String(item.id);

    const body = document.createElement("div");
    body.className = "card-body";

    const top = document.createElement("div");
    top.className = "card-top";

    const title = document.createElement("span");
    title.className = "card-title";
    title.textContent = item.title;

    const status = document.createElement("span");
    status.className = "card-status";
    status.textContent = item.enabled ? "已保留" : "已取消";

    const summary = document.createElement("p");
    summary.className = "card-summary";
    summary.textContent = item.summary;

    top.appendChild(title);
    top.appendChild(status);
    body.appendChild(top);
    body.appendChild(summary);
    card.appendChild(index);
    card.appendChild(body);

    card.addEventListener("click", () => toggleItem(item.id));
    card.addEventListener("mouseenter", () => setHover(item.id));
    card.addEventListener("mouseleave", () => setHover(null));

    el.summaryList.appendChild(card);
  });
}

/** 生成同步更新的 Markdown 文本（只包含已保留条目） */
function buildMarkdown() {
  const activeItems = state.items.filter((item) => item.enabled);
  if (state.items.length === 0) return "";
  if (activeItems.length === 0) {
    return `# ${state.imageName || "图片关键信息总结"}\n\n> 当前未保留任何关键信息，请点击标注或卡片恢复。\n`;
  }

  const lines = [
    `# ${state.imageName || "图片关键信息总结"}`,
    "",
    `> 共保留 ${activeItems.length} / ${state.items.length} 条关键信息（由 focus-pin 生成）`,
    "",
  ];
  activeItems.forEach((item) => {
    lines.push(`${item.id}. **${item.title}**：${item.summary}`);
  });
  return lines.join("\n") + "\n";
}

function renderMarkdown() {
  const md = buildMarkdown();
  el.markdownOutput.value = md;
  const hasActive = state.items.some((item) => item.enabled);
  el.copyMdBtn.disabled = !hasActive;
  el.downloadMdBtn.disabled = !hasActive;
}

function renderAll() {
  renderAnnotations();
  renderSummaryList();
  renderMarkdown();
}

/** 复制 Markdown 到剪贴板（含旧版浏览器兼容降级） */
async function copyMarkdown() {
  const text = el.markdownOutput.value;
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    showToast("已复制 Markdown 总结");
  } catch {
    el.markdownOutput.select();
    document.execCommand("copy");
    showToast("已复制 Markdown 总结");
  }
}

/** 导出为本地 .md 文件 */
function downloadMarkdown() {
  const text = el.markdownOutput.value;
  if (!text) return;
  const baseName = (state.imageName || "focus-pin-summary")
    .replace(/（.*?）/g, "")
    .replace(/\.[^/.]+$/, "")
    .trim();
  const fileName = `${baseName || "focus-pin-summary"}-summary.md`;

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

/** 绑定全部交互事件 */
function bindEvents() {
  const triggerUpload = () => el.fileInput.click();
  el.uploadBtn.addEventListener("click", triggerUpload);
  el.changeImageBtn.addEventListener("click", triggerUpload);
  el.dropzoneUploadBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    triggerUpload();
  });

  el.tryDemoBtn.addEventListener("click", loadDemoSlide);
  el.dropzoneDemoBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    loadDemoSlide();
  });

  el.reanalyzeBtn.addEventListener("click", analyzeCurrentImage);
  el.restoreAllBtn.addEventListener("click", restoreAllItems);
  el.copyMdBtn.addEventListener("click", copyMarkdown);
  el.downloadMdBtn.addEventListener("click", downloadMarkdown);

  el.hideDisabledToggle.addEventListener("change", () => {
    state.hideDisabled = el.hideDisabledToggle.checked;
    renderAnnotations();
  });

  el.fileInput.addEventListener("change", () => {
    const file = el.fileInput.files && el.fileInput.files[0];
    if (file) handleImageFile(file);
    // 重置 value，确保连续选择同一张图片也能触发 change
    el.fileInput.value = "";
  });

  // 拖拽上传支持
  el.dropzone.addEventListener("click", triggerUpload);
  el.dropzone.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      triggerUpload();
    }
  });
  ["dragenter", "dragover"].forEach((evt) => {
    el.dropzone.addEventListener(evt, (ev) => {
      ev.preventDefault();
      el.dropzone.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    el.dropzone.addEventListener(evt, (ev) => {
      ev.preventDefault();
      el.dropzone.classList.remove("is-dragover");
    });
  });
  el.dropzone.addEventListener("drop", (ev) => {
    const file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
    if (file) handleImageFile(file);
  });

  // 全局粘贴截图（Ctrl+V）支持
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

// 初始化入口
bindEvents();
fetchStatus();
renderAll();
