"""视觉定位与三模态讲义分析模型调用层（纯 Python 3 标准库，零第三方依赖）。

支持两种主流 API 格式：
1. OpenAI 兼容格式（OpenAI、通义千问 Qwen-VL、SiliconFlow、OpenRouter 等）
2. Google Gemini 原生格式

v3 新增：
- 跨帧三模态融合分析（板书 OCR + 圈画/箭头定位 + 老师语音讲解对齐）
- 输出四类渐进注意点：problem（题目）/ step（步骤）/ mark（圈画）/ speech（口诀）
"""

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from demo_data import get_demo_lecture_data, get_demo_result

# ---------- 单图/单帧 Prompt ----------
SYSTEM_PROMPT = (
    "你是一个基于视觉注意力的图片关键信息提取助手。"
    "请仔细观察图片（如 PPT 截图、教程画面、网页截图、视频关键帧），"
    "模拟人类阅读时的注意力聚焦，找出图中最值得关注的 3 到 5 个核心信息区域。"
    "必须只输出一个合法的 JSON 对象，不要输出任何额外解释或 Markdown。"
)

USER_PROMPT = """请识别图中 3–5 个最关键的信息区域，并严格按以下 JSON 结构返回：
{
  "items": [
    {
      "id": 1,
      "bbox": [0.05, 0.08, 0.92, 0.22],
      "title": "简短标题",
      "summary": "用一句话概括该区域传达的核心信息。"
    }
  ]
}

字段要求：
1. id：从 1 开始连续递增的整数，按阅读重要性排序。
2. bbox：归一化坐标 [x1, y1, x2, y2]，所有数值必须在 0~1 之间，左上角为 (0, 0)，右下角为 (1, 1)，且满足 x1 < x2、y1 < y2。
3. title：中文简短标题，控制在 10 个字以内。
4. summary：中文一句话总结，控制在 30 个字以内。
5. 仅输出 JSON 对象本身。"""

# ---------- v3 多帧板书讲题三模态融合 Prompt ----------
LECTURE_SYSTEM_PROMPT = (
    "你是一位精通教学板书分析与结构化讲义编写的多模态 AI 助教。"
    "用户会提供按时间顺序抽取的多张视频关键帧（如黑板讲题、白板推导、PPT 演示），"
    "以及每帧时间段对应的老师口述语音文本。"
    "请你做【跨帧增量注意力分析】：\n"
    "1. 题目/问题区域作为独立注意点（kind='problem'），不要忽略。\n"
    "2. 后续每一帧新增的板书公式、解题步骤必须逐条作为新的注意点（kind='step'），不要把整块黑板揉成一条！\n"
    "3. 老师用笔/粉笔圈出来的椭圆、圆圈、下划线、箭头指向等重点标记必须单独标注（kind='mark'）。\n"
    "4. 老师口头强调的解题口诀、易错点或通法总结（即使黑板字少），提炼为口诀注意点（kind='speech'）。\n"
    "5. 避免在不同帧重复标注完全未变化的旧内容。\n"
    "必须只输出合法 JSON 对象，不要输出任何额外解释或 Markdown。"
)

LECTURE_USER_PROMPT = """请结合以下按时间顺序排列的关键帧画面及老师对应口述，输出不重复的渐进注意点数组 `attentionPoints`：
{
  "attentionPoints": [
    {
      "id": 1,
      "frameIndex": 0,
      "timestamp": "00:12",
      "kind": "problem",
      "bbox": [0.06, 0.16, 0.94, 0.30],
      "title": "题干与求解目标",
      "boardText": "准确 OCR 识别出的黑板/屏幕公式或文字",
      "drawnMark": "描述老师圈画、箭头、下划线等视觉标记（无则填空字符串）",
      "speechNote": "结合本段语音提炼老师口头强调的核心提示或口诀",
      "summary": "30 字以内一句话总结"
    }
  ]
}

严格要求：
- `frameIndex` 从 0 开始，必须指向该注意点**首次完整清晰出现**的那一帧索引。
- `kind` 只能取 `"problem"`、`"step"`、`"mark"`、`"speech"` 四种之一。
- `bbox` 为归一化坐标 `[x1, y1, x2, y2]`，范围 `0~1`。
- `title` 控制在 12 字以内，清晰体现序号/类型（如 `步骤2：分离常数`、`圈画：局部奇函数`）。
- 按讲题推进顺序排列，总数建议 4–12 条，仅输出 JSON 对象本身。"""

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

REQUEST_TIMEOUT_SECONDS = 90
VALID_KINDS = {"problem", "step", "mark", "speech"}


def _build_user_prompt(frame_timestamp: Optional[str] = None) -> str:
    if frame_timestamp:
        return (
            f"{USER_PROMPT}\n\n"
            f"补充上下文：当前图片为视频第 {frame_timestamp} 处抽取的关键帧，"
            "请优先聚焦本帧新出现的核心内容。"
        )
    return USER_PROMPT


def resolve_runtime_config() -> Dict[str, Any]:
    """根据环境变量判断当前运行模式（live / demo）与所用模型。"""
    provider_pref = os.getenv("LLM_PROVIDER", "auto").strip().lower() or "auto"

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    openai_base = os.getenv("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL).strip() or DEFAULT_OPENAI_BASE_URL
    openai_model = os.getenv("OPENAI_MODEL", DEFAULT_OPENAI_MODEL).strip() or DEFAULT_OPENAI_MODEL

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_base = os.getenv("GEMINI_BASE_URL", DEFAULT_GEMINI_BASE_URL).strip() or DEFAULT_GEMINI_BASE_URL
    gemini_model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL

    openai_cfg = {
        "mode": "live",
        "provider": "openai",
        "api_key": openai_key,
        "base_url": openai_base.rstrip("/"),
        "model": openai_model,
        "has_api_key": True,
    }
    gemini_cfg = {
        "mode": "live",
        "provider": "gemini",
        "api_key": gemini_key,
        "base_url": gemini_base.rstrip("/"),
        "model": gemini_model,
        "has_api_key": True,
    }
    demo_cfg = {
        "mode": "demo",
        "provider": "demo",
        "api_key": "",
        "base_url": "",
        "model": "built-in-demo",
        "has_api_key": False,
    }

    if provider_pref == "openai":
        return openai_cfg if openai_key else demo_cfg
    if provider_pref == "gemini":
        return gemini_cfg if gemini_key else demo_cfg
    if openai_key:
        return openai_cfg
    if gemini_key:
        return gemini_cfg
    return demo_cfg


def _post_json(url: str, headers: Dict[str, str], payload: Dict[str, Any]) -> Dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        raw_body = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw_body)


def _format_http_error(err: urllib.error.HTTPError, provider: str) -> str:
    detail = ""
    try:
        detail = err.read().decode("utf-8", errors="replace").strip()
    except Exception:
        detail = ""
    if len(detail) > 260:
        detail = detail[:260] + "..."
    return f"{provider} API 请求失败（HTTP {err.code}）：{detail or err.reason}"


def call_openai_vision(
    image_b64: str,
    mime_type: str,
    config: Dict[str, Any],
    prompt_text: str = USER_PROMPT,
) -> str:
    url = f"{config['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
    }
    payload: Dict[str, Any] = {
        "model": config["model"],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_text},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                    },
                ],
            },
        ],
    }

    try:
        result = _post_json(url, headers, payload)
    except urllib.error.HTTPError as err:
        if err.code == 400 and "response_format" in payload:
            payload.pop("response_format", None)
            try:
                result = _post_json(url, headers, payload)
            except urllib.error.HTTPError as retry_err:
                raise RuntimeError(_format_http_error(retry_err, "OpenAI")) from retry_err
        else:
            raise RuntimeError(_format_http_error(err, "OpenAI")) from err

    try:
        content = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as err:
        raise RuntimeError(f"OpenAI 响应结构异常：{err}") from err
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return str(content)


def call_gemini_vision(
    image_b64: str,
    mime_type: str,
    config: Dict[str, Any],
    prompt_text: str = USER_PROMPT,
) -> str:
    url = f"{config['base_url']}/models/{config['model']}:generateContent"
    headers = {
        "x-goog-api-key": config["api_key"],
        "Content-Type": "application/json",
    }
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt_text},
                    {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                ],
            }
        ],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }

    try:
        result = _post_json(url, headers, payload)
    except urllib.error.HTTPError as err:
        raise RuntimeError(_format_http_error(err, "Gemini")) from err

    try:
        parts = result["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    except (KeyError, IndexError, TypeError) as err:
        raise RuntimeError(f"Gemini 响应结构异常：{err}") from err
    if not text.strip():
        raise RuntimeError("Gemini 返回了空文本，请检查图片或模型配置。")
    return text


def call_openai_lecture(
    frames: List[Dict[str, Any]],
    transcript_text: str,
    config: Dict[str, Any],
) -> str:
    """一次发送多帧关键帧与对应语音文本，执行跨帧三模态融合分析。"""
    url = f"{config['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
    }
    user_content: List[Dict[str, Any]] = [{"type": "text", "text": LECTURE_USER_PROMPT}]
    for idx, frame in enumerate(frames[:6]):
        ts = frame.get("timestampLabel") or f"帧{idx + 1}"
        speech = str(frame.get("speechSegment") or "").strip()
        caption = f"\n--- 关键帧 frameIndex={idx}, 时间={ts} ---"
        if speech:
            caption += f"\n对应老师口述：{speech}"
        user_content.append({"type": "text", "text": caption})
        b64 = str(frame.get("imageBase64") or "").strip()
        mime = str(frame.get("mimeType") or "image/jpeg").strip()
        if b64:
            if b64.startswith("data:") and "," in b64:
                b64 = b64.split(",", 1)[1]
            user_content.append(
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
            )
    if transcript_text.strip():
        user_content.append({"type": "text", "text": f"\n--- 完整语音参考 ---\n{transcript_text.strip()[:4000]}"})

    payload: Dict[str, Any] = {
        "model": config["model"],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": LECTURE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    }
    try:
        result = _post_json(url, headers, payload)
    except urllib.error.HTTPError as err:
        if err.code == 400 and "response_format" in payload:
            payload.pop("response_format", None)
            result = _post_json(url, headers, payload)
        else:
            raise RuntimeError(_format_http_error(err, "OpenAI")) from err

    try:
        content = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as err:
        raise RuntimeError(f"OpenAI 多帧响应结构异常：{err}") from err
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return str(content)


def call_gemini_lecture(
    frames: List[Dict[str, Any]],
    transcript_text: str,
    config: Dict[str, Any],
) -> str:
    """使用 Gemini 原生接口交错发送多帧时间戳、语音与图像。"""
    url = f"{config['base_url']}/models/{config['model']}:generateContent"
    headers = {
        "x-goog-api-key": config["api_key"],
        "Content-Type": "application/json",
    }
    parts: List[Dict[str, Any]] = [{"text": LECTURE_USER_PROMPT}]
    for idx, frame in enumerate(frames[:6]):
        ts = frame.get("timestampLabel") or f"帧{idx + 1}"
        speech = str(frame.get("speechSegment") or "").strip()
        caption = f"\n--- 关键帧 frameIndex={idx}, 时间={ts} ---"
        if speech:
            caption += f"\n对应老师口述：{speech}"
        parts.append({"text": caption})
        b64 = str(frame.get("imageBase64") or "").strip()
        mime = str(frame.get("mimeType") or "image/jpeg").strip()
        if b64:
            if b64.startswith("data:") and "," in b64:
                b64 = b64.split(",", 1)[1]
            parts.append({"inline_data": {"mime_type": mime, "data": b64}})
    if transcript_text.strip():
        parts.append({"text": f"\n--- 完整语音参考 ---\n{transcript_text.strip()[:4000]}"})

    payload = {
        "systemInstruction": {"parts": [{"text": LECTURE_SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    try:
        result = _post_json(url, headers, payload)
    except urllib.error.HTTPError as err:
        raise RuntimeError(_format_http_error(err, "Gemini")) from err

    try:
        res_parts = result["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in res_parts if isinstance(p, dict))
    except (KeyError, IndexError, TypeError) as err:
        raise RuntimeError(f"Gemini 多帧响应结构异常：{err}") from err
    if not text.strip():
        raise RuntimeError("Gemini 返回了空文本。")
    return text


def extract_json_payload(raw_text: str) -> Dict[str, Any]:
    """从模型文本回复中鲁棒提取 JSON 对象（兼容 Markdown 代码块包裹）。"""
    cleaned = (raw_text or "").strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"items": parsed}
    except json.JSONDecodeError:
        pass

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        try:
            parsed = json.loads(fence_match.group(1).strip())
            if isinstance(parsed, dict):
                return parsed
            if isinstance(parsed, list):
                return {"items": parsed}
        except json.JSONDecodeError:
            pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    raise RuntimeError("未能从模型输出中解析出合法 JSON，请重试或更换视觉模型。")


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _clean_bbox(raw_bbox: Any) -> List[float]:
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return [0.1, 0.1, 0.9, 0.9]
    try:
        coords = [float(v) for v in raw_bbox]
    except (TypeError, ValueError):
        return [0.1, 0.1, 0.9, 0.9]
    if 1.0 < max(coords) <= 1000.0:
        coords = [v / 1000.0 for v in coords]
    x1, y1, x2, y2 = (_clamp(v) for v in coords)
    if x1 > x2:
        x1, x2 = x2, x1
    if y1 > y2:
        y1, y2 = y2, y1
    min_size = 0.02
    if x2 - x1 < min_size:
        x2 = min(1.0, x1 + min_size) if x1 + min_size <= 1.0 else x2
        x1 = max(0.0, x2 - min_size)
    if y2 - y1 < min_size:
        y2 = min(1.0, y1 + min_size) if y1 + min_size <= 1.0 else y2
        y1 = max(0.0, y2 - min_size)
    return [round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)]


def _clean_text(value: Any, max_len: int, fallback: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:max_len] if text else fallback


def normalize_items(raw_items: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_items, list):
        raise RuntimeError("模型返回结果缺少 items 列表。")
    cleaned: List[Dict[str, Any]] = []
    for raw in raw_items[:5]:
        if not isinstance(raw, dict):
            continue
        idx = len(cleaned) + 1
        cleaned.append(
            {
                "id": idx,
                "bbox": _clean_bbox(raw.get("bbox")),
                "title": _clean_text(raw.get("title"), 10, f"关键区域{idx}"),
                "summary": _clean_text(raw.get("summary"), 30, "AI 识别到的画面重点信息。"),
            }
        )
    if not cleaned:
        raise RuntimeError("模型未识别到有效的信息区域，请换一张清晰图片重试。")
    return cleaned


def normalize_attention_points(
    raw_points: Any,
    frames: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """清洗跨帧三模态注意力节点列表。"""
    if not isinstance(raw_points, list):
        raise RuntimeError("模型返回结果缺少 attentionPoints 列表。")
    frame_count = max(1, len(frames))
    cleaned: List[Dict[str, Any]] = []
    for raw in raw_points[:16]:
        if not isinstance(raw, dict):
            continue
        idx = len(cleaned) + 1
        try:
            fidx = int(raw.get("frameIndex", 0))
        except (TypeError, ValueError):
            fidx = 0
        fidx = max(0, min(frame_count - 1, fidx))
        kind = str(raw.get("kind", "step")).strip().lower()
        if kind not in VALID_KINDS:
            kind = "step"
        ts = str(raw.get("timestamp") or frames[fidx].get("timestampLabel") or "00:00").strip()
        cleaned.append(
            {
                "id": idx,
                "frameIndex": fidx,
                "timestamp": ts,
                "kind": kind,
                "bbox": _clean_bbox(raw.get("bbox")),
                "title": _clean_text(raw.get("title"), 14, f"注意点 {idx}"),
                "boardText": _clean_text(raw.get("boardText"), 120, ""),
                "drawnMark": _clean_text(raw.get("drawnMark"), 100, ""),
                "speechNote": _clean_text(raw.get("speechNote"), 140, ""),
                "summary": _clean_text(raw.get("summary"), 40, "AI 识别到的关键推进节点。"),
            }
        )
    if not cleaned:
        raise RuntimeError("模型未返回有效注意力节点，请重试。")
    return cleaned


def analyze_image(
    image_b64: str,
    mime_type: str,
    is_demo_image: bool = False,
    demo_slide_index: int = 1,
    frame_timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    """分析单张图片或单个视频关键帧；无 API Key 时自动返回演示模式结果。"""
    config = resolve_runtime_config()
    if config["mode"] == "demo":
        return get_demo_result(
            is_demo_image=is_demo_image,
            demo_slide_index=demo_slide_index,
            frame_timestamp=frame_timestamp,
        )

    prompt_text = _build_user_prompt(frame_timestamp)
    if config["provider"] == "gemini":
        raw_text = call_gemini_vision(image_b64, mime_type, config, prompt_text=prompt_text)
    else:
        raw_text = call_openai_vision(image_b64, mime_type, config, prompt_text=prompt_text)

    payload = extract_json_payload(raw_text)
    items = normalize_items(payload.get("items"))
    prefix = f"[{frame_timestamp}] " if frame_timestamp else ""
    return {
        "mode": "live",
        "provider": config["provider"],
        "model": config["model"],
        "notice": f"{prefix}已通过 {config['provider']}（{config['model']}）完成视觉定位识别。",
        "items": items,
    }


def analyze_lecture_frames(
    frames: List[Dict[str, Any]],
    transcript_text: str = "",
    is_demo: bool = False,
) -> Dict[str, Any]:
    """v3 核心：对多张视频关键帧 + 对应语音进行跨帧三模态融合分析。"""
    config = resolve_runtime_config()
    if config["mode"] == "demo":
        if is_demo:
            return get_demo_lecture_data()

        # 上传真实本地视频但未配置 API Key 时，不编造假板书文字，而是保留真实时间戳与语音段
        placeholder_points: List[Dict[str, Any]] = []
        for idx, frame in enumerate(frames):
            ts = str(frame.get("timestampLabel") or f"帧{idx + 1}")
            speech = str(frame.get("speechSegment") or "").strip()
            kind = "problem" if idx == 0 else "step"
            placeholder_points.append(
                {
                    "id": idx + 1,
                    "frameIndex": idx,
                    "timestamp": ts,
                    "kind": kind,
                    "bbox": [0.06, 0.14, 0.94, 0.86],
                    "title": "题目与初始板书" if idx == 0 else f"关键帧 #{idx + 1} 推进",
                    "boardText": "（演示模式未调用真实 OCR；配置 .env API Key 后将自动识别板书与公式）",
                    "drawnMark": "（待启用真实视觉模型识别圈画、箭头与下划线）",
                    "speechNote": speech or "未导入本段字幕；点击「导入/编辑语音稿」粘贴或导入 .srt/.vtt 即可按帧对齐。",
                    "summary": speech[:30] if speech else f"第 {ts} 处捕捉到板书/画面增量变化。",
                }
            )
        return {
            "mode": "demo",
            "provider": "demo",
            "model": "built-in-demo",
            "notice": (
                "当前为演示模式（未检测到 API Key）：已保留你的真实关键帧时间戳和已导入语音。"
                "在 .env 中填入 OPENAI_API_KEY 或 GEMINI_API_KEY 后点击「三模态融合分析」，即可启用真实板书 OCR + 圈画定位 + 语音讲义提炼！"
            ),
            "attentionPoints": placeholder_points,
        }

    if config["provider"] == "gemini":
        raw_text = call_gemini_lecture(frames, transcript_text, config)
    else:
        raw_text = call_openai_lecture(frames, transcript_text, config)

    payload = extract_json_payload(raw_text)
    points = normalize_attention_points(
        payload.get("attentionPoints") or payload.get("items"),
        frames,
    )
    return {
        "mode": "live",
        "provider": config["provider"],
        "model": config["model"],
        "notice": (
            f"已通过 {config['provider']}（{config['model']}）完成 {len(frames)} 帧三模态融合分析，"
            f"共提炼 {len(points)} 个渐进注意点。"
        ),
        "attentionPoints": points,
    }
