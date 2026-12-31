/**
 * focus-pin v3 浏览器端零依赖视频关键帧抽取与字幕对齐引擎
 *
 * 借鉴 GitHub 经典开源方案：
 * 1. blackboard 模式（lecture-to-notes / course2md）：
 *    - 瞬时运动探测（+0.35s 前探），跳过老师转身/大幅走动遮挡黑板的瞬间
 *    - 与上一保留帧对比新增高对比笔迹面积占比（strokeGain），捕捉每一步新公式与圈画
 * 2. slides 模式（PySceneDetect ContentDetector）：
 *    - 自适应采样 + 全局与 4×3 局部块场景变化检测
 * 3. 64-bit dHash 感知哈希去重（slides-extractor）
 * 4. 内置纯 JS SRT / VTT / `[MM:SS] 文本` 字幕解析与按帧时间区间对齐
 */

(function (global) {
  "use strict";

  function formatTimestamp(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const mins = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return hours > 0 ? `${pad(hours)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
  }

  function timecodeToSeconds(tc) {
    const parts = String(tc || "").trim().replace(",", ".").split(":");
    if (parts.length === 3) {
      return Number(parts[0]) * 3600 + Number(parts[1]) * 60 + Number(parts[2]);
    }
    if (parts.length === 2) {
      return Number(parts[0]) * 60 + Number(parts[1]);
    }
    return Math.max(0, Number(tc) || 0);
  }

  function rgbaToGray(rgba) {
    const count = rgba.length / 4;
    const gray = new Float32Array(count);
    for (let i = 0; i < count; i++) {
      const o = i * 4;
      gray[i] = 0.299 * rgba[o] + 0.587 * rgba[o + 1] + 0.114 * rgba[o + 2];
    }
    return gray;
  }

  function computeMeanAbsDiff(a, b) {
    let sum = 0;
    const len = Math.min(a.length, b.length);
    for (let i = 0; i < len; i++) {
      sum += Math.abs(a[i] - b[i]) / 255;
    }
    return len > 0 ? sum / len : 0;
  }

  /** 板书增量检测：对比上一保留帧新增高对比笔迹的像素占比 */
  function computeStrokeGain(refGray, currGray) {
    let changed = 0;
    const len = Math.min(refGray.length, currGray.length);
    for (let i = 0; i < len; i++) {
      if (Math.abs(currGray[i] - refGray[i]) > 26) changed++;
    }
    return Number(Math.min(1, (changed / Math.max(1, len)) * 4.5).toFixed(4));
  }

  /** PPT 翻页场景变化分：全局平均差 + 4×3 网格最大局部块差 */
  function computeSceneScore(prevGray, currGray, width, height) {
    const globalDiff = computeMeanAbsDiff(prevGray, currGray);
    const rows = 3;
    const cols = 4;
    const bw = Math.floor(width / cols);
    const bh = Math.floor(height / rows);
    let maxBlockDiff = 0;

    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        let sum = 0;
        let cnt = 0;
        for (let y = r * bh; y < (r + 1) * bh; y++) {
          for (let x = c * bw; x < (c + 1) * bw; x++) {
            const idx = y * width + x;
            sum += Math.abs(currGray[idx] - prevGray[idx]) / 255;
            cnt++;
          }
        }
        const avg = cnt > 0 ? sum / cnt : 0;
        if (avg > maxBlockDiff) maxBlockDiff = avg;
      }
    }
    return Number((0.55 * globalDiff + 0.45 * maxBlockDiff).toFixed(4));
  }

  function computeDHash(videoEl, hashCanvas, hashCtx) {
    hashCtx.drawImage(videoEl, 0, 0, 9, 8);
    const gray = rgbaToGray(hashCtx.getImageData(0, 0, 9, 8).data);
    let hi = 0;
    let lo = 0;
    let bitIndex = 0;
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        const bit = gray[r * 9 + c + 1] > gray[r * 9 + c] ? 1 : 0;
        if (bitIndex < 32) {
          hi = ((hi << 1) | bit) >>> 0;
        } else {
          lo = ((lo << 1) | bit) >>> 0;
        }
        bitIndex++;
      }
    }
    return { hi, lo };
  }

  function popcount32(n) {
    let x = n >>> 0;
    let count = 0;
    while (x !== 0) {
      x &= x - 1;
      count++;
    }
    return count;
  }

  function hammingDistance(a, b) {
    return popcount32(a.hi ^ b.hi) + popcount32(a.lo ^ b.lo);
  }

  function seekVideo(video, targetTime) {
    return new Promise((resolve, reject) => {
      const clamped = Math.max(0, Math.min(targetTime, Math.max(0, (video.duration || 0) - 0.05)));
      if (Math.abs(video.currentTime - clamped) < 0.02 && video.readyState >= 2) {
        resolve();
        return;
      }
      const onSeeked = () => {
        cleanup();
        resolve();
      };
      const onError = () => {
        cleanup();
        reject(new Error("视频定位失败，可能是浏览器不支持该编码格式。"));
      };
      const cleanup = () => {
        video.removeEventListener("seeked", onSeeked);
        video.removeEventListener("error", onError);
      };
      video.addEventListener("seeked", onSeeked);
      video.addEventListener("error", onError);
      video.currentTime = clamped;
    });
  }

  function captureFrameDataUrl(video, maxDim = 1280, quality = 0.86) {
    const srcW = video.videoWidth || 1280;
    const srcH = video.videoHeight || 720;
    const scale = Math.min(1, maxDim / Math.max(srcW, srcH));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(srcW * scale));
    canvas.height = Math.max(1, Math.round(srcH * scale));
    const ctx = canvas.getContext("2d");
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", quality);
  }

  function assignTimeRanges(frames, duration) {
    for (let i = 0; i < frames.length; i++) {
      const curr = frames[i];
      curr.startSec = i === 0 ? 0 : Number(((frames[i - 1].timestamp + curr.timestamp) / 2).toFixed(2));
      curr.endSec = i < frames.length - 1
        ? Number(((curr.timestamp + frames[i + 1].timestamp) / 2).toFixed(2))
        : Number(Math.max(duration || 0, curr.timestamp).toFixed(2));
    }
    return frames;
  }

  /**
   * 轻量浏览器端声学能量（RMS 突增）曲线：无额外依赖，解码失败时静默返回 null
   */
  async function extractBrowserProsodyCurve(file, durationSec) {
    try {
      const AudioCtx = global.AudioContext || global.webkitAudioContext;
      if (!AudioCtx) return null;
      const buf = await file.arrayBuffer();
      const ctx = new AudioCtx();
      const audioBuf = await ctx.decodeAudioData(buf);
      const ch = audioBuf.getChannelData(0);
      const sr = audioBuf.sampleRate;
      const dur = Math.max(1, Math.ceil(durationSec || audioBuf.duration));
      const rmsPerSec = new Float32Array(dur);
      let mean = 0;
      for (let s = 0; s < dur; s++) {
        const start = s * sr;
        const end = Math.min(ch.length, (s + 1) * sr);
        let sum = 0;
        let cnt = 0;
        const step = Math.max(1, Math.floor((end - start) / 4000));
        for (let i = start; i < end; i += step) {
          sum += ch[i] * ch[i];
          cnt++;
        }
        const rms = cnt > 0 ? Math.sqrt(sum / cnt) : 0;
        rmsPerSec[s] = rms;
        mean += rms;
      }
      mean /= dur;
      let variance = 0;
      for (let s = 0; s < dur; s++) variance += (rmsPerSec[s] - mean) ** 2;
      const std = Math.sqrt(variance / dur) || 1e-6;
      const scores = new Float32Array(dur);
      for (let s = 0; s < dur; s++) {
        const z = Math.max(0, (rmsPerSec[s] - mean) / std);
        scores[s] = Math.min(1, z / 3.0);
      }
      if (ctx.close) await ctx.close();
      return scores;
    } catch {
      return null;
    }
  }

  /**
   * 抽取视频关键帧（支持 blackboard 防遮挡增量模式 与 slides 翻页模式）
   */
  async function extractVideoKeyframes(file, options = {}, onProgress = () => {}) {
    const mode = options.mode === "slides" ? "slides" : "blackboard";
    const maxFrames = Math.max(1, Number(options.maxFrames) || 6);
    const threshold = Math.max(0.05, Math.min(0.8, Number(options.threshold) || 0.16));
    const minGapSec = Math.max(0.5, Number(options.minGapSec) || 2.0);
    const dedupDistance = Math.max(0, Number(options.dedupDistance) || 6);

    const objectUrl = URL.createObjectURL(file);
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    video.src = objectUrl;

    try {
      await new Promise((resolve, reject) => {
        video.onloadedmetadata = () => resolve();
        video.onerror = () =>
          reject(new Error("无法解码该视频文件，建议使用 MP4（H.264）或 WebM 格式。"));
      });

      const duration = Number(video.duration) || 0;
      if (!isFinite(duration) || duration <= 0) {
        throw new Error("无法获取视频时长，请换一个本地视频文件重试。");
      }

      // 尝试本地提取声学能量曲线（零 Token 语调/音量加权，失败则静默降级为纯视觉）
      const prosodyScores = await extractBrowserProsodyCurve(file, duration);

      const sampleW = 64;
      const sampleH = 36;
      const sampleCanvas = document.createElement("canvas");
      sampleCanvas.width = sampleW;
      sampleCanvas.height = sampleH;
      const sampleCtx = sampleCanvas.getContext("2d", { willReadFrequently: true });

      const hashCanvas = document.createElement("canvas");
      hashCanvas.width = 9;
      hashCanvas.height = 8;
      const hashCtx = hashCanvas.getContext("2d", { willReadFrequently: true });

      const targetSamples = mode === "blackboard"
        ? Math.min(80, Math.max(12, Math.ceil(duration / 1.5)))
        : Math.min(75, Math.max(12, Math.ceil(duration / 2.0)));
      const step = duration / targetSamples;
      const sampleTimes = [];
      for (let i = 0; i < targetSamples; i++) {
        sampleTimes.push(Math.min(duration - 0.1, i * step + 0.05));
      }

      const candidates = [];
      const fallbackPeaks = [];
      const seenHashes = [];
      let prevGray = null;
      let lastKeptGray = null;
      let lastKeepTime = -1e9;

      for (let i = 0; i < sampleTimes.length; i++) {
        const ts = sampleTimes[i];
        await seekVideo(video, ts);
        sampleCtx.drawImage(video, 0, 0, sampleW, sampleH);
        const currGray = rgbaToGray(sampleCtx.getImageData(0, 0, sampleW, sampleH).data);

        if (lastKeptGray === null) {
          const hash = computeDHash(video, hashCanvas, hashCtx);
          candidates.push({ timestamp: ts, sceneScore: 1.0, hash, stable: true });
          seenHashes.push(hash);
          lastKeptGray = currGray;
          lastKeepTime = ts;
        } else if (mode === "blackboard") {
          // 防遮挡前探 +0.35s：检测瞬时画面运动量，跳过老师走动挡板的模糊帧
          let isStable = true;
          if (ts + 0.35 < duration - 0.05) {
            await seekVideo(video, ts + 0.35);
            sampleCtx.drawImage(video, 0, 0, sampleW, sampleH);
            const probeGray = rgbaToGray(sampleCtx.getImageData(0, 0, sampleW, sampleH).data);
            const motion = computeMeanAbsDiff(currGray, probeGray);
            if (motion > 0.09) isStable = false;
          }
          const score = computeStrokeGain(lastKeptGray, currGray);
          fallbackPeaks.push({ timestamp: ts, sceneScore: score });
          if (isStable && score >= threshold && ts - lastKeepTime >= minGapSec) {
            await seekVideo(video, ts);
            const hash = computeDHash(video, hashCanvas, hashCtx);
            const isDup = seenHashes.some((h) => hammingDistance(hash, h) <= 2);
            if (!isDup || score >= threshold * 1.4) {
              candidates.push({ timestamp: ts, sceneScore: score, hash, stable: true });
              seenHashes.push(hash);
              lastKeptGray = currGray;
              lastKeepTime = ts;
            }
          }
        } else {
          const score = prevGray ? computeSceneScore(prevGray, currGray, sampleW, sampleH) : 0;
          fallbackPeaks.push({ timestamp: ts, sceneScore: score });
          if (score >= threshold && ts - lastKeepTime >= minGapSec) {
            const hash = computeDHash(video, hashCanvas, hashCtx);
            const isDup = seenHashes.some((h) => hammingDistance(hash, h) <= dedupDistance);
            if (!isDup) {
              candidates.push({ timestamp: ts, sceneScore: score, hash, stable: true });
              seenHashes.push(hash);
              lastKeptGray = currGray;
              lastKeepTime = ts;
            }
          }
        }

        prevGray = currGray;
        const pct = Math.round(((i + 1) / sampleTimes.length) * 75);
        const modeTip = mode === "blackboard" ? "板书增量与防遮挡检测" : "场景切换检测";
        onProgress(pct, `${modeTip}中... ${formatTimestamp(ts)} / ${formatTimestamp(duration)}`);
      }

      // 候补保底：如果画面变化太小导致帧数过少，补采高变化点确保覆盖讲题全程
      const desiredMin = Math.min(maxFrames, Math.max(2, Math.min(4, Math.floor(duration / 4) + 1)));
      if (candidates.length < desiredMin && fallbackPeaks.length > 0) {
        const sortedPeaks = [...fallbackPeaks].sort((a, b) => b.sceneScore - a.sceneScore);
        for (const peak of sortedPeaks) {
          if (candidates.length >= desiredMin) break;
          const tooClose = candidates.some(
            (c) => Math.abs(c.timestamp - peak.timestamp) < Math.max(1.0, duration / (desiredMin * 2))
          );
          if (!tooClose) candidates.push({ timestamp: peak.timestamp, sceneScore: peak.sceneScore });
        }
      }

      let selected = candidates;
      if (selected.length > maxFrames) {
        const first = selected[0];
        const rest = selected.slice(1).sort((a, b) => b.sceneScore - a.sceneScore);
        selected = [first, ...rest.slice(0, maxFrames - 1)];
      }
      selected.sort((a, b) => a.timestamp - b.timestamp);

      const frames = [];
      for (let i = 0; i < selected.length; i++) {
        const item = selected[i];
        await seekVideo(video, item.timestamp);
        const dataUrl = captureFrameDataUrl(video, 1280, 0.86);
        const tsLabel = formatTimestamp(item.timestamp);
        const secIdx = Math.min(prosodyScores ? prosodyScores.length - 1 : 0, Math.max(0, Math.round(item.timestamp)));
        const pScore = prosodyScores ? Number((prosodyScores[secIdx] || 0).toFixed(2)) : 0;
        const triggerReason = pScore >= 0.45
          ? `画面变化 ${item.sceneScore.toFixed(2)} + 音量突增 ${pScore.toFixed(2)}`
          : `画面变化 ${item.sceneScore.toFixed(2)}`;
        frames.push({
          id: i + 1,
          timestamp: Number(item.timestamp.toFixed(2)),
          timestampLabel: tsLabel,
          sceneScore: Number(item.sceneScore.toFixed(2)),
          prosodyScore: pScore,
          triggerReason,
          fileName: `${file.name.replace(/\.[^/.]+$/, "")}-${tsLabel.replace(/:/g, "-")}.jpg`,
          dataUrl,
          mimeType: "image/jpeg",
          isDemoImage: false,
          demoSlideIndex: 1,
          speechSegment: "",
        });
        const pct = 75 + Math.round(((i + 1) / selected.length) * 25);
        onProgress(pct, `正在导出稳定关键帧 ${i + 1} / ${selected.length}...`);
      }

      assignTimeRanges(frames, duration);
      const baseline = Math.max(1, Math.ceil(duration));
      const tokenSavedPercent = Number((((baseline - frames.length) / baseline) * 100).toFixed(1));
      return {
        videoName: file.name,
        duration: Number(duration.toFixed(2)),
        engine: mode === "blackboard" ? "browser-blackboard" : "browser-slides",
        tokenSavedPercent,
        frames,
      };
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  }

  /** 纯 JS 字幕解析（兼容离线双击打开 index.html） */
  function parseSubtitleText(rawText) {
    const raw = String(rawText || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n").trim();
    if (!raw) return [];
    const cleaned = raw.replace(/^WEBVTT[^\n]*\n+/i, "").trim();

    if (cleaned.includes("-->")) {
      const blocks = cleaned.split(/\n\s*\n/);
      const arrowRe = /(\d{1,2}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?)\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?)/;
      const segs = [];
      for (const block of blocks) {
        const lines = block.split("\n").map((l) => l.trim()).filter(Boolean);
        let tIdx = -1;
        let match = null;
        for (let i = 0; i < lines.length; i++) {
          const m = lines[i].match(arrowRe);
          if (m) {
            tIdx = i;
            match = m;
            break;
          }
        }
        if (tIdx === -1 || !match) continue;
        const start = timecodeToSeconds(match[1]);
        const end = Math.max(start, timecodeToSeconds(match[2]));
        const text = lines.slice(tIdx + 1).join(" ").replace(/<[^>]+>/g, "").trim();
        if (text) segs.push({ start, end, text });
      }
      if (segs.length) return segs;
    }

    const lineRe = /^[\[\(]?(\d{1,2}:\d{2}(?::\d{2})?)[\]\)]?\s*[-—:：]?\s*(.+)$/;
    const segs = [];
    for (const line of cleaned.split("\n")) {
      const s = line.trim();
      if (!s) continue;
      const m = s.match(lineRe);
      if (m) {
        const t = timecodeToSeconds(m[1]);
        segs.push({ start: t, end: t + 8, text: m[2].trim() });
      } else if (segs.length) {
        segs[segs.length - 1].text += " " + s;
      } else {
        segs.push({ start: 0, end: 10, text: s });
      }
    }
    for (let i = 0; i < segs.length - 1; i++) {
      if (segs[i + 1].start > segs[i].start) segs[i].end = segs[i + 1].start;
    }
    return segs;
  }

  function alignSubtitlesToFrames(segments, frames, duration = 0) {
    if (!Array.isArray(frames) || !frames.length) return frames;
    assignTimeRanges(frames, duration);
    for (const frame of frames) {
      const fs = Number(frame.startSec || 0);
      const fe = Number(frame.endSec || fs + 10);
      const matched = [];
      for (const seg of segments) {
        const mid = (seg.start + seg.end) / 2;
        if ((seg.start < fe && seg.end > fs) || (mid >= fs && mid <= fe)) {
          if (seg.text) matched.push(seg.text);
        }
      }
      frame.speechSegment = matched.join(" ").trim();
    }
    return frames;
  }

  global.FocusPinVideo = {
    formatTimestamp,
    extractVideoKeyframes,
    parseSubtitleText,
    alignSubtitlesToFrames,
  };
})(window);
