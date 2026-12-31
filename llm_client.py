"""视觉定位模型调用层（纯 Python 3 标准库，零第三方依赖）。

支持两种主流 API 格式：
1. OpenAI 兼容格式（OpenAI、通义千问 Qwen-VL、SiliconFlow、OpenRouter 等）
2. Google Gemini 原生格式

如果环境变量中未配置任何 API Key，会自动回退到演示模式（demo_data.py）。
"""

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List

from demo_data import get_demo_result

# 系统提示词：约束模型以严格 JSON 格式返回视觉注意力区域
SYSTEM_PROMPT = (
    "你是一个基于视觉注意力的图片关键信息提取助手。"
    "请仔细观察图片（如 PPT 截图、教程画面、网页截图），"
    "模拟人类阅读时的注意力聚焦，找出图中最值得关注的 3 到 5 个核心信息区域。"
    "必须只输出一个合法的 JSON 对象，不要输出任何额外解释或 Markdown。"
)

# 用户提示词：明确每个字段的含义、坐标范围和字数上限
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

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

# 调用大模型接口的超时时间（秒）
REQUEST_TIMEOUT_SECONDS = 60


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

    # auto 模式：优先 OpenAI 兼容接口，其次 Gemini
    if openai_key:
        return openai_cfg
    if gemini_key:
        return gemini_cfg
    return demo_cfg


def _post_json(url: str, headers: Dict[str, str], payload: Dict[str, Any]) -> Dict[str, Any]:
    """发送 POST JSON 请求并解析响应 JSON。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        raw_body = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw_body)


def _format_http_error(err: urllib.error.HTTPError, provider: str) -> str:
    """将 HTTP 错误体整理成便于排错的中文提示。"""
    detail = ""
    try:
        detail = err.read().decode("utf-8", errors="replace").strip()
    except Exception:
        detail = ""
    if len(detail) > 260:
        detail = detail[:260] + "..."
    return f"{provider} API 请求失败（HTTP {err.code}）：{detail or err.reason}"


def call_openai_vision(image_b64: str, mime_type: str, config: Dict[str, Any]) -> str:
    """调用 OpenAI 兼容格式的 /chat/completions 视觉接口。"""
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
                    {"type": "text", "text": USER_PROMPT},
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
        # 容错：部分第三方 OpenAI 兼容网关不支持 response_format，去掉该字段自动重试一次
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

    # 部分模型可能将 content 返回为分段列表
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    return str(content)


def call_gemini_vision(image_b64: str, mime_type: str, config: Dict[str, Any]) -> str:
    """调用 Google Gemini 原生 generateContent 视觉接口。"""
    url = f"{config['base_url']}/models/{config['model']}:generateContent"
    # 使用请求头传递 Key，避免密钥出现在 URL 查询参数中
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
                    {"text": USER_PROMPT},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": image_b64,
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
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


def extract_json_payload(raw_text: str) -> Dict[str, Any]:
    """从模型文本回复中鲁棒提取 JSON 对象（兼容 Markdown 代码块包裹）。"""
    cleaned = (raw_text or "").strip()

    # 1. 直接解析
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"items": parsed}
    except json.JSONDecodeError:
        pass

    # 2. 提取 ```json ... ``` 代码块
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

    # 3. 截取最外层 { ... }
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
    """清洗并归一化坐标框为 [x1, y1, x2, y2]（范围 0~1）。"""
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return [0.1, 0.1, 0.9, 0.9]

    try:
        coords = [float(v) for v in raw_bbox]
    except (TypeError, ValueError):
        return [0.1, 0.1, 0.9, 0.9]

    # 部分视觉模型（如某些 Gemini / Qwen 版本）会返回 0~1000 的千分比坐标，这里自动归一化
    max_val = max(coords)
    if 1.0 < max_val <= 1000.0:
        coords = [v / 1000.0 for v in coords]

    x1, y1, x2, y2 = (_clamp(v) for v in coords)

    # 修正可能颠倒的起点与终点
    if x1 > x2:
        x1, x2 = x2, x1
    if y1 > y2:
        y1, y2 = y2, y1

    # 保证最小宽高至少 0.02，避免框退化成一条线或一个点
    min_size = 0.02
    if x2 - x1 < min_size:
        if x1 + min_size <= 1.0:
            x2 = x1 + min_size
        else:
            x1 = max(0.0, x2 - min_size)
    if y2 - y1 < min_size:
        if y1 + min_size <= 1.0:
            y2 = y1 + min_size
        else:
            y1 = max(0.0, y2 - min_size)

    return [round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)]


def _clean_text(value: Any, max_len: int, fallback: str) -> str:
    """去除多余空白并按字符上限截断文本。"""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return fallback
    return text[:max_len]


def normalize_items(raw_items: Any) -> List[Dict[str, Any]]:
    """清洗模型返回的标注列表，统一字段、重排编号并限制最多 5 条。"""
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


def analyze_image(image_b64: str, mime_type: str, is_demo_image: bool = False) -> Dict[str, Any]:
    """分析单张图片的关键信息区域；无 API Key 时自动返回演示模式结果。"""
    config = resolve_runtime_config()
    if config["mode"] == "demo":
        return get_demo_result(is_demo_image=is_demo_image)

    if config["provider"] == "gemini":
        raw_text = call_gemini_vision(image_b64, mime_type, config)
    else:
        raw_text = call_openai_vision(image_b64, mime_type, config)

    payload = extract_json_payload(raw_text)
    items = normalize_items(payload.get("items"))

    return {
        "mode": "live",
        "provider": config["provider"],
        "model": config["model"],
        "notice": f"已通过 {config['provider']}（{config['model']}）完成视觉定位识别。",
        "items": items,
    }
