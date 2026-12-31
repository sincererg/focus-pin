"""演示模式（Demo Mode）内置数据。

保留 v1 单图示例、v2 3帧示例视频，并新增 v3 核心：
5 帧渐进板书讲题三模态完整示例（demo-board-1.svg ~ demo-board-5.svg），
覆盖「题目注意点 / 逐步板书 / 圈画重点 / 老师口述」四类渐进注意点。
"""

from copy import deepcopy
from typing import Any, Dict, List, Optional

# ---------------- v1 单图示例 ----------------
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

DEMO_SLIDE_2_ITEMS: List[Dict[str, Any]] = [
    {
        "id": 1,
        "bbox": [0.05, 0.06, 0.95, 0.21],
        "title": "智能抽帧核心原理",
        "summary": "融合场景变化检测与感知哈希去重，精准筛出有效关键帧。",
    },
    {
        "id": 2,
        "bbox": [0.05, 0.26, 0.48, 0.68],
        "title": "分块场景变化检测",
        "summary": "对比相邻帧全局与局部网格差异，捕捉翻页与代码更新瞬间。",
    },
    {
        "id": 3,
        "bbox": [0.52, 0.26, 0.95, 0.68],
        "title": "dHash 感知去重",
        "summary": "用 64 位差异哈希计算汉明距离，过滤重复页与静态冗余帧。",
    },
    {
        "id": 4,
        "bbox": [0.05, 0.74, 0.95, 0.92],
        "title": "三引擎自动适配",
        "summary": "支持浏览器零依赖及 FFmpeg/OpenCV 引擎。",
    },
]

DEMO_SLIDE_3_ITEMS: List[Dict[str, Any]] = [
    {
        "id": 1,
        "bbox": [0.05, 0.06, 0.95, 0.21],
        "title": "AI 插件与技能封装",
        "summary": "将抽帧与标注打包为反重力与 Codex 通用技能。",
    },
    {
        "id": 2,
        "bbox": [0.05, 0.26, 0.56, 0.68],
        "title": "插件目录标准结构",
        "summary": "用清单与技能文档声明触发场景与脚本工作流。",
    },
    {
        "id": 3,
        "bbox": [0.60, 0.26, 0.95, 0.68],
        "title": "时间轴笔记导出",
        "summary": "按时间戳汇总多帧保留要点，一键复制或导出完整笔记。",
    },
    {
        "id": 4,
        "bbox": [0.05, 0.74, 0.95, 0.92],
        "title": "实战落地收益",
        "summary": "十分钟课程视频压缩为几张关键帧，大幅降低分析耗时与成本。",
    },
]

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

_DEMO_SLIDE_MAP: Dict[int, List[Dict[str, Any]]] = {
    1: DEMO_SLIDE_ITEMS,
    2: DEMO_SLIDE_2_ITEMS,
    3: DEMO_SLIDE_3_ITEMS,
}


# ---------------- v3 板书讲题三模态渐进示例 ----------------
DEMO_LECTURE_FRAMES: List[Dict[str, Any]] = [
    {
        "id": 1,
        "timestamp": 12,
        "timestampLabel": "00:12",
        "startSec": 0,
        "endSec": 22,
        "sceneScore": 1.0,
        "fileName": "demo-board-1.svg",
        "speechSegment": (
            "来看黑板上的这道题，难倒了很多同学。设函数 f(x) 等于 (x+1)² 除以 (x²+1)，"
            "最大值是 M，最小值是 m，问 M+m 等于多少。"
        ),
    },
    {
        "id": 2,
        "timestamp": 32,
        "timestampLabel": "00:32",
        "startSec": 22,
        "endSec": 49,
        "sceneScore": 0.41,
        "fileName": "demo-board-2.svg",
        "speechSegment": (
            "求这种题必须先观察函数特征。分母 x²+1 恒正，所以定义域是全体实数 (-∞, +∞)，"
            "关于原点对称。"
        ),
    },
    {
        "id": 3,
        "timestamp": 66,
        "timestampLabel": "01:06",
        "startSec": 49,
        "endSec": 84,
        "sceneScore": 0.56,
        "fileName": "demo-board-3.svg",
        "speechSegment": (
            "先把分子展开成 x²+2x+1，上面有 x²+1 下面也有 x²+1，当成整体除下来，"
            "就变形为 1 + 2x/(x²+1)。"
        ),
    },
    {
        "id": 4,
        "timestamp": 102,
        "timestampLabel": "01:42",
        "startSec": 84,
        "endSec": 125,
        "sceneScore": 0.64,
        "fileName": "demo-board-4.svg",
        "speechSegment": (
            "原函数本身既非奇也非偶，但你看我圈出来的这一块 2x/(x²+1)，"
            "满足 f(-x) = -f(x)，它是奇函数！图像一定关于原点 (0,0) 对称，看出来就能秒解！"
        ),
    },
    {
        "id": 5,
        "timestamp": 170,
        "timestampLabel": "02:50",
        "startSec": 125,
        "endSec": 173,
        "sceneScore": 0.72,
        "fileName": "demo-board-5.svg",
        "speechSegment": (
            "再加 1 就是上加下减，把对称中心 (0,0) 向上平移 1 个单位到 (0,1)。"
            "所以最大值点与最小值点也关于 (0,1) 对称，M+m = 2×1 = 2，就像已知两点求中点纵坐标。"
        ),
    },
]

DEMO_LECTURE_POINTS: List[Dict[str, Any]] = [
    {
        "id": 1,
        "frameIndex": 0,
        "timestamp": "00:12",
        "kind": "problem",
        "bbox": [0.06, 0.16, 0.94, 0.30],
        "title": "题干与求解目标",
        "boardText": "设函数 f(x) = (x+1)² / (x²+1) 的最大值为 M，最小值为 m，求 M + m",
        "drawnMark": "黄色圆圈圈出 M、m，下划线标出求解目标 M+m",
        "speechNote": "老师提醒：求最值和时不要盲目展开求导，先观察函数结构与奇偶对称特征。",
        "summary": "明确题干函数与求解目标 M + m。",
    },
    {
        "id": 2,
        "frameIndex": 1,
        "timestamp": "00:32",
        "kind": "step",
        "bbox": [0.46, 0.34, 0.88, 0.44],
        "title": "步骤1：确认定义域",
        "boardText": "定义域：(-∞, +∞)",
        "drawnMark": "在原函数右侧写下定义域范围",
        "speechNote": "老师强调：分母 x²+1 恒大于 0，定义域为全体实数，满足讨论奇偶性的对称前提。",
        "summary": "确认定义域为全体实数，关于原点对称。",
    },
    {
        "id": 3,
        "frameIndex": 2,
        "timestamp": "01:06",
        "kind": "step",
        "bbox": [0.08, 0.44, 0.44, 0.64],
        "title": "步骤2：分离常数",
        "boardText": "f(x) = (x²+2x+1)/(x²+1) = 1 + 2x/(x²+1)",
        "drawnMark": "对齐等号分两行展开并拆出常数 1",
        "speechNote": "老师口述：把分子里的 x²+1 当成整体除下来，拆成常数 1 加上分式 2x/(x²+1)。",
        "summary": "展开分子并分离出常数 1 与分式项。",
    },
    {
        "id": 4,
        "frameIndex": 3,
        "timestamp": "01:42",
        "kind": "mark",
        "bbox": [0.16, 0.54, 0.84, 0.69],
        "title": "圈画：局部奇函数",
        "boardText": "g(x) = 2x/(x²+1) → 奇函数 → 关于 (0, 0) 对称",
        "drawnMark": "黄色椭圆圈出 2x/(x²+1)，两条箭头分别指向「奇」与「关于 (0,0) 对称」",
        "speechNote": "老师重点强调：原函数本身不具奇偶性，但圈出来的这块满足 f(-x)=-f(x)，关于原点对称，看出来就能秒解！",
        "summary": "圈出局部奇函数项并指向原点对称性质。",
    },
    {
        "id": 5,
        "frameIndex": 4,
        "timestamp": "02:14",
        "kind": "step",
        "bbox": [0.08, 0.72, 0.58, 0.81],
        "title": "步骤3：平移对称中心",
        "boardText": "⇒ f(x) 关于 (0, 1) 对称",
        "drawnMark": "双箭头推出对称中心坐标 (0, 1)",
        "speechNote": "老师口诀：常数项 +1 符合「上加下减」，把对称中心 (0,0) 整体向上平移 1 个单位到 (0,1)。",
        "summary": "加 1 向上平移，对称中心变为 (0, 1)。",
    },
    {
        "id": 6,
        "frameIndex": 4,
        "timestamp": "02:50",
        "kind": "step",
        "bbox": [0.08, 0.83, 0.56, 0.93],
        "title": "步骤4：秒解最值和",
        "boardText": "∴ M + m = 2 × 1 = 2",
        "drawnMark": "双下划线突出最终答案 2",
        "speechNote": "老师总结：图像关于 (0,1) 中心对称，最大值点与最小值点也必关于 (0,1) 对称，两者之和等于纵坐标的 2 倍。",
        "summary": "最值点中心对称，秒得 M + m = 2。",
    },
    {
        "id": 7,
        "frameIndex": 4,
        "timestamp": "02:50",
        "kind": "speech",
        "bbox": [0.60, 0.72, 0.93, 0.93],
        "title": "通法口诀提炼",
        "boardText": "中心对称函数 (a, b) ⇒ f_max + f_min = 2b",
        "drawnMark": "板书右下角方法总结框",
        "speechNote": "老师类比：求中心对称最值和，与已知两点求中点纵坐标完全同一道理。",
        "summary": "提炼中心对称最值和通用公式 2b。",
    },
]

DEMO_LECTURE_TRANSCRIPT = "\n".join(
    f"[{f['timestampLabel']}] {f['speechSegment']}" for f in DEMO_LECTURE_FRAMES
)


def get_demo_result(
    is_demo_image: bool = False,
    demo_slide_index: int = 1,
    frame_timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    """返回深拷贝的演示模式单图/单帧结果。"""
    if is_demo_image:
        items = _DEMO_SLIDE_MAP.get(int(demo_slide_index or 1), DEMO_SLIDE_ITEMS)
    else:
        items = DEMO_GENERIC_ITEMS

    notice = (
        "当前为演示模式（未检测到 API Key），展示内置示例标注；"
        "在 .env 中填入 OPENAI_API_KEY 或 GEMINI_API_KEY 即可启用真实 AI 识别。"
    )
    if frame_timestamp:
        notice = f"[{frame_timestamp}] {notice}"

    return {
        "mode": "demo",
        "provider": "demo",
        "model": "built-in-demo",
        "notice": notice,
        "items": deepcopy(items),
    }


def get_demo_video_manifest() -> Dict[str, Any]:
    """返回 v2 兼容的 3 帧 PPT 示例视频清单。"""
    return {
        "mode": "demo",
        "engine": "built-in-demo",
        "videoName": "focus-pin-v2-demo.mp4（内置示例视频）",
        "duration": 540,
        "frames": [
            {
                "id": 1,
                "demoSlideIndex": 1,
                "timestamp": 12,
                "timestampLabel": "00:12",
                "sceneScore": 1.0,
                "fileName": "demo-slide.svg",
                "items": deepcopy(DEMO_SLIDE_ITEMS),
            },
            {
                "id": 2,
                "demoSlideIndex": 2,
                "timestamp": 155,
                "timestampLabel": "02:35",
                "sceneScore": 0.68,
                "fileName": "demo-slide-2.svg",
                "items": deepcopy(DEMO_SLIDE_2_ITEMS),
            },
            {
                "id": 3,
                "demoSlideIndex": 3,
                "timestamp": 408,
                "timestampLabel": "06:48",
                "sceneScore": 0.74,
                "fileName": "demo-slide-3.svg",
                "items": deepcopy(DEMO_SLIDE_3_ITEMS),
            },
        ],
    }


def get_demo_lecture_data() -> Dict[str, Any]:
    """返回 v3 核心：5 帧渐进板书讲题三模态完整演示数据。"""
    return {
        "mode": "demo",
        "provider": "demo",
        "model": "built-in-lecture-demo",
        "engine": "built-in-blackboard-demo",
        "videoName": "高一数学期末_奇偶性函数最值.mp4（板书讲题示例）",
        "duration": 173,
        "notice": (
            "当前为 v3 三模态板书讲题演示：完整呈现【题目注意点 + 逐步板书推导 + 黄色圈画/箭头 + 老师口述】。"
            "点击右侧「旁侧文档」可实时预览讲义，点击任意标注或卡片可取消/恢复并同步更新。"
        ),
        "transcript": DEMO_LECTURE_TRANSCRIPT,
        "frames": deepcopy(DEMO_LECTURE_FRAMES),
        "attentionPoints": deepcopy(DEMO_LECTURE_POINTS),
    }
