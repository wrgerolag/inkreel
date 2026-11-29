"""S1 故事分析（M2.3）：事件表 + 全局角色簿，经 LLM 契约 + 外置提示词。

长篇分卷滑窗：按窗口切章，逐窗携带前情摘要（carry_summary）防遗忘；
角色簿跨窗按名合并取最新，作为跨卷一致性锚点。引擎可 mock 可云，内核不含模型名。
"""
from __future__ import annotations

import json

from inkreel.adapters.base import LLMAdapter

from .models import Chapter, CharacterProfile, Event, StoryAnalysis
from .prompts import render_named


def parse_analysis(raw: str) -> tuple[StoryAnalysis, str]:
    """解析 LLM 返回的故事分析 JSON；非法输入抛 ValueError（确定性失败）。"""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"故事分析返回非合法 JSON：{e}") from e
    if not isinstance(data, dict):
        raise ValueError("故事分析须为 JSON 对象")
    events = [
        Event(
            chapter_id=e.get("chapter_id", ""),
            summary=e.get("summary", ""),
            characters=list(e.get("characters", [])),
            thread=e.get("thread", ""),
            emotion=e.get("emotion", ""),
            est_duration=float(e.get("est_duration", 0) or 0),
        )
        for e in data.get("events", [])
        if isinstance(e, dict)
    ]
    book = [
        CharacterProfile(
            name=c.get("name", ""),
            appearance=c.get("appearance", ""),
            relations=c.get("relations", ""),
            notes=c.get("notes", ""),
        )
        for c in data.get("character_book", [])
        if isinstance(c, dict) and c.get("name")
    ]
    return StoryAnalysis(events=events, character_book=book), data.get("carry_summary", "")


def merge_character_books(*books: list[CharacterProfile]) -> list[CharacterProfile]:
    """按名合并角色簿，后出的非空字段覆盖先前（取最新一致性锚点）。"""
    merged: dict[str, CharacterProfile] = {}
    for book in books:
        for p in book:
            old = merged.get(p.name)
            if old is None:
                merged[p.name] = p
            else:
                merged[p.name] = CharacterProfile(
                    name=p.name,
                    appearance=p.appearance or old.appearance,
                    relations=p.relations or old.relations,
                    notes=p.notes or old.notes,
                )
    return list(merged.values())


def chunk_chapters(chapters: list[Chapter], window_chars: int) -> list[list[Chapter]]:
    """按字符预算把章节分组为滑窗；单章超预算时独占一窗（不切散章节）。"""
    windows: list[list[Chapter]] = []
    current: list[Chapter] = []
    size = 0
    for c in chapters:
        clen = len(c.text)
        if current and size + clen > window_chars:
            windows.append(current)
            current = []
            size = 0
        current.append(c)
        size += clen
    if current:
        windows.append(current)
    return windows


def analyze_story(
    chapters: list[Chapter], llm: LLMAdapter, window_chars: int = 20000
) -> StoryAnalysis:
    if not chapters:
        return StoryAnalysis()
    all_events: list[Event] = []
    books: list[list[CharacterProfile]] = []
    carry = ""
    for window in chunk_chapters(chapters, window_chars):
        novel_text = "\n\n".join(f"{c.title}\n{c.text}" for c in window)
        carry_block = f"前情摘要（跨卷一致性锚点）：\n{carry}" if carry else ""
        prompt = render_named(
            "story_analysis", novel_text=novel_text, carry_summary=carry_block
        )
        raw = llm.complete(prompt, schema={"kind": "analysis"})
        analysis, new_carry = parse_analysis(raw)
        all_events.extend(analysis.events)
        books.append(analysis.character_book)
        carry = new_carry or carry
    return StoryAnalysis(events=all_events, character_book=merge_character_books(*books))