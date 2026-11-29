"""S2 剧本 + S3 分镜分批生成（M2.4）：经 LLM 契约 + 外置提示词。

S2：事件表 + 角色簿 → 剧本文本。
S3：剧本按场切批，每批生成镜头后合并；角色簿为跨批一致性锚点，批间携带前批摘要
防遗忘；镜头 ID 全局重排保证跨批唯一。引擎可 mock 可云，内核不含模型名。
"""
from __future__ import annotations

import json
import re

from inkreel.adapters.base import LLMAdapter

from .models import CharacterProfile, Event, Shot, StoryAnalysis
from .prompts import render_named


def format_events(events: list[Event]) -> str:
    if not events:
        return "（无事件）"
    lines = []
    for i, e in enumerate(events, 1):
        chars = "、".join(e.characters) if e.characters else "—"
        lines.append(
            f"{i}. [{e.chapter_id or '—'}] {e.summary}"
            f"（角色：{chars}；线索：{e.thread or '—'}；情绪：{e.emotion or '—'}；预估时长：{e.est_duration:g}s）"
        )
    return "\n".join(lines)


def format_character_book(book: list[CharacterProfile]) -> str:
    if not book:
        return "（无角色）"
    return "\n".join(
        f"- {c.name}：外貌={c.appearance or '—'}；关系={c.relations or '—'}；伏笔={c.notes or '—'}"
        for c in book
    )


def generate_script(analysis: StoryAnalysis, llm: LLMAdapter) -> str:
    prompt = render_named(
        "script",
        events=format_events(analysis.events),
        character_book=format_character_book(analysis.character_book),
    )
    return llm.complete(prompt, schema={"kind": "script"})


def parse_shots(raw: str) -> list[Shot]:
    """解析 LLM 返回的分镜 JSON 数组；非法输入抛 ValueError（确定性失败）。"""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"分镜返回非合法 JSON：{e}") from e
    if not isinstance(data, list):
        raise ValueError("分镜须为 JSON 数组")
    shots = []
    for d in data:
        if not isinstance(d, dict):
            continue
        shots.append(
            Shot(
                id=str(d.get("id", "")),
                description=d.get("description", ""),
                scene_id=d.get("scene_id", ""),
                dialogue=list(d.get("dialogue", [])),
                emotion=d.get("emotion", ""),
                camera=d.get("camera", ""),
                duration=float(d.get("duration", 0) or 0),
                characters=list(d.get("characters", [])),
            )
        )
    return shots


_SCENE_HEADING = re.compile(
    r"^[ \t]*第[0-9一二三四五六七八九十百千零两]+场[^\n]*", re.MULTILINE
)


def split_scenes(script: str) -> list[str]:
    """按「第N场」标题切场；无标题时整篇作为单批；空白返回空列表。"""
    text = script.replace("\r\n", "\n").strip()
    if not text:
        return []
    matches = list(_SCENE_HEADING.finditer(text))
    if not matches:
        return [text]
    scenes = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        chunk = text[m.start() : end].strip()
        if chunk:
            scenes.append(chunk)
    preamble = text[: matches[0].start()].strip()
    if preamble and scenes:
        scenes[0] = preamble + "\n" + scenes[0]
    return scenes


def generate_storyboard(
    script: str,
    character_book: list[CharacterProfile],
    llm: LLMAdapter,
    batch_size: int = 2,
) -> list[Shot]:
    """分批生成分镜：每批 batch_size 场（每场约数镜，合计约 10~15 镜/批）。

    角色簿注入每批作一致性锚点；批间携带前批末镜摘要承接叙事；合并后全局重排镜头 ID。
    """
    scenes = split_scenes(script)
    if not scenes:
        return []
    book_text = format_character_book(character_book)
    batches = [scenes[i : i + batch_size] for i in range(0, len(scenes), batch_size)]
    all_shots: list[Shot] = []
    carry = ""
    for bi, batch in enumerate(batches, 1):
        ctx_lines = [f"当前为第 {bi}/{len(batches)} 批。"]
        if carry:
            ctx_lines.append(f"前批摘要（承接叙事，保持角色/场景一致）：\n{carry}")
        ctx_lines.append("镜头 id 本批内从 sh1 编号即可，合并时会全局重排。")
        prompt = render_named(
            "storyboard",
            script="\n\n".join(batch),
            character_book=book_text,
            batch_context="\n".join(ctx_lines),
        )
        raw = llm.complete(prompt, schema={"kind": "shots"})
        shots = parse_shots(raw)
        all_shots.extend(shots)
        if shots:
            last = shots[-1]
            carry = f"末镜：{last.description}（场景 {last.scene_id or '—'}）"
    for i, shot in enumerate(all_shots, 1):
        shot.id = f"sh{i}"
    return all_shots