"""演示模式（Demo Mode）内置数据。

当用户尚未配置 OPENAI_API_KEY 或 GEMINI_API_KEY 时，
后端会直接返回这里预设的关键信息标注，确保项目拉下来就能零报错体验完整交互。
"""

from copy import deepcopy
from typing import Any, Dict, List

# 与 web/demo-slide.svg 四个版块严丝合缝对齐的示例标注
DEMO_SLIDE_ITEMS: List[Dict[str, Any]] = [
    {
        "id": 1,
        "bbox": [0.05, 0.06, 0.95, 0.21],
        "title": "核心标题与目标",
        "summary": "定义基于视觉注意力的图片关键信息标注系统核心目标。",
    },
    {
        "id": 2,
        "bbox": [0.05, 0.26, 0.56, 0.68],
        "title": "三步处理流水线",
        "summary": "展示图片输入、视觉模型定位与交互式总结的完整链路。",
    },
    {
        "id": 3,
        "bbox": [0.60, 0.26, 0.95, 0.68],
        "title": "核心设计指标",
        "summary": "列出归一化坐标、零构建前端与演示回退等工程特性。",
    },
    {
        "id": 4,
        "bbox": [0.05, 0.74, 0.95, 0.92],
        "title": "版本演进结论",
        "summary": "单图版本开箱即用，后续将扩展视频关键帧自动抽取。",
    },
]

# 用户上传任意本地图片、但未配置 API Key 时返回的通用构图示例标注
DEMO_GENERIC_ITEMS: List[Dict[str, Any]] = [
    {
        "id": 1,
        "bbox": [0.06, 0.06, 0.94, 0.20],
        "title": "顶部标题区域",
        "summary": "演示模式占位标注：通常用于展示页面主题或核心标题。",
    },
    {
        "id": 2,
        "bbox": [0.06, 0.25, 0.58, 0.70],
        "title": "左侧核心内容",
        "summary": "演示模式占位标注：常为主要图表、代码或说明文字区域。",
    },
    {
        "id": 3,
        "bbox": [0.62, 0.25, 0.94, 0.70],
        "title": "右侧辅助信息",
        "summary": "演示模式占位标注：常用于展示关键指标、侧栏或参数列表。",
    },
    {
        "id": 4,
        "bbox": [0.06, 0.75, 0.94, 0.93],
        "title": "底部结论区域",
        "summary": "演示模式占位标注：常用于呈现总结观点或后续行动项。",
    },
]


def get_demo_result(is_demo_image: bool = False) -> Dict[str, Any]:
    """返回深拷贝的演示模式结果，避免外部修改污染内置模板。"""
    items = DEMO_SLIDE_ITEMS if is_demo_image else DEMO_GENERIC_ITEMS
    return {
        "mode": "demo",
        "provider": "demo",
        "model": "built-in-demo",
        "notice": (
            "当前为演示模式（未检测到 API Key），展示内置示例标注；"
            "在 .env 中填入 OPENAI_API_KEY 或 GEMINI_API_KEY 即可启用真实 AI 识别。"
        ),
        "items": deepcopy(items),
    }
