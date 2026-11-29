"""流水线步骤目录（按模式）。步骤定义稳定；具体引擎由能力路由解析。

共享前段 S0~S3（M2 真实逻辑）：S0 导入解析 → S1 故事分析 → S2 剧本改编 → S3 分镜/分格表。
comic：共享前段 + S5 画面 + 漫画分支 C1/C3。
video：共享前段 + S5 关键帧 + 视频分支 V1/V3。
S4 视觉设定（资产层锁定）随 S5 真引擎在 M3/M4 接入；dual 双产出编排留待 M5。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StepDef:
    id: str
    name: str
    desc: str
    capability: str
    kind: str


_SHARED_FRONT: list[StepDef] = [
    StepDef("S0", "导入解析", "小说 txt/epub → 章节列表（确定性解析，无引擎依赖）", "parse", "chapters"),
    StepDef("S1", "故事分析", "事件表 + 全局角色簿；长篇分卷滑窗摘要防遗忘（LLM）", "llm", "analysis"),
    StepDef("S2", "剧本改编", "事件表 + 角色簿 → 场次/台词/旁白剧本（LLM）", "llm", "script"),
]

COMIC_STEPS: list[StepDef] = [
    *_SHARED_FRONT,
    StepDef("S3", "分镜/分格表", "按场分批生成后合并；分格与镜头为独立规格，共享故事单元（v2.2 §2.3）", "llm", "board"),
    StepDef("S4", "视觉设定", "角色/服装/场景/道具资产定义与参考图（资产层锁定，S5 画面注入）", "llm", "assets"),
    StepDef("S5", "分格图像生成", "画面主引擎 + 角色参考注入（共享资产层）", "image.anime", "panels"),
    StepDef("C1", "排版与对白文字", "气泡布点 + 中文烘焙（后期排版层，非模型渲染）", "typeset", "typeset"),
    StepDef("C3", "页面合成与导出", "拼页 → PDF/PNG/分格包；可移交视频分支 L1 动态化", "typeset", "export"),
]

VIDEO_STEPS: list[StepDef] = [
    *_SHARED_FRONT,
    StepDef("S3", "分镜表", "镜头表 + 目标片长估算；锁定后 V2a 生成正式配音与定时（非试读）", "llm", "board"),
    StepDef("S4", "视觉设定", "角色/服装/场景/道具资产定义与参考图（资产层锁定，S5 画面注入）", "llm", "assets"),
    StepDef("S5", "关键帧生成", "首帧/末帧 + 角色参考注入（共享资产层）", "image.anime", "frames"),
    StepDef("V1", "视频片段", "L0~L3 四档混合策略（mock 阶段以假片段示意）", "video", "clips"),
    StepDef("V3", "配音与合成", "TTS + 混音 + 字幕 + FFmpeg 合成导出", "video", "final"),
]

DUAL_STEPS: list[StepDef] = [
    *_SHARED_FRONT,
    StepDef("S3", "分镜表", "镜头表 + 目标片长估算；锁定后 V2a 生成正式配音与定时（非试读）", "llm", "board"),
    StepDef("S4", "视觉设定", "角色/服装/场景/道具资产定义与参考图（资产层锁定，S5 画面注入）", "llm", "assets"),
    StepDef("S5", "关键帧/分格生成", "双分支共享画面源 + 角色参考注入", "image.anime", "panels"),
    StepDef("C1", "漫画排版", "气泡布点 + 中文烘焙", "typeset", "typeset"),
    StepDef("C3", "漫画导出", "拼页 → PDF/PNG/分格包", "typeset", "export"),
    StepDef("V1", "视频片段", "L0~L3 四档混合策略", "video", "clips"),
    StepDef("V3", "视频合成", "TTS + 混音 + 字幕 + FFmpeg 合成导出", "video", "final"),
]


def steps_for(mode: str) -> list[StepDef]:
    if mode == "video":
        return VIDEO_STEPS
    if mode == "dual":
        return DUAL_STEPS
    return COMIC_STEPS