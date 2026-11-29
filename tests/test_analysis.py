"""S1 故事分析单测（M2.3）：事件表 + 角色簿 + 长篇滑窗摘要（LLM 契约，mock 可测）。"""
import json

import pytest

from inkreel.adapters.base import LLMAdapter
from inkreel.core.analysis import (
    analyze_story,
    chunk_chapters,
    merge_character_books,
    parse_analysis,
)
from inkreel.core.models import Chapter, CharacterProfile, Event, StoryAnalysis
from inkreel.plugins.mock import MockLLM

_ANALYSIS_JSON = json.dumps(
    {
        "events": [
            {
                "chapter_id": "ch1",
                "summary": "少年阿灯雪夜捡到纸灯",
                "characters": ["阿灯"],
                "thread": "主线·羁绊",
                "emotion": "好奇",
                "est_duration": 40,
            }
        ],
        "character_book": [
            {"name": "阿灯", "appearance": "少年", "relations": "主角", "notes": "提灯独行"}
        ],
        "carry_summary": "阿灯捡到纸灯。",
    },
    ensure_ascii=False,
)


def test_parse_analysis_valid():
    analysis, carry = parse_analysis(_ANALYSIS_JSON)
    assert isinstance(analysis, StoryAnalysis)
    assert len(analysis.events) == 1
    assert analysis.events[0].summary == "少年阿灯雪夜捡到纸灯"
    assert analysis.events[0].est_duration == 40
    assert analysis.character_book[0].name == "阿灯"
    assert carry == "阿灯捡到纸灯。"


def test_parse_analysis_tolerates_missing_fields():
    analysis, carry = parse_analysis('{"events": [{"summary": "只有摘要"}]}')
    assert analysis.events[0].chapter_id == ""
    assert analysis.events[0].characters == []
    assert analysis.character_book == []
    assert carry == ""


def test_parse_analysis_invalid_raises():
    with pytest.raises(ValueError):
        parse_analysis("这不是 JSON")
    with pytest.raises(ValueError):
        parse_analysis('["数组而非对象"]')


def test_merge_character_books_dedupes_by_name():
    a = [CharacterProfile(name="阿灯", appearance="少年", notes="旧")]
    b = [CharacterProfile(name="阿灯", appearance="少年阿灯", notes="新"), CharacterProfile(name="守灯人")]
    merged = merge_character_books(a, b)
    assert len(merged) == 2
    by_name = {c.name: c for c in merged}
    assert by_name["阿灯"].appearance == "少年阿灯"
    assert by_name["阿灯"].notes == "新"
    assert "守灯人" in by_name


def test_chunk_chapters_respects_window():
    chapters = [Chapter(id=f"ch{i}", title=f"第{i}章", text="字" * 100, index=i) for i in range(5)]
    windows = chunk_chapters(chapters, window_chars=250)
    assert [len(w) for w in windows] == [2, 2, 1]


def test_chunk_chapters_oversize_single():
    chapters = [Chapter(id="ch1", title="巨章", text="字" * 500, index=0)]
    windows = chunk_chapters(chapters, window_chars=100)
    assert len(windows) == 1 and len(windows[0]) == 1


def test_analyze_story_short_with_mock():
    chapters = [Chapter(id="ch1", title="第一章 雪夜", text="少年阿灯捡到纸灯。", index=0)]
    analysis = analyze_story(chapters, MockLLM())
    assert len(analysis.events) >= 1
    assert any(c.name == "阿灯" for c in analysis.character_book)


def test_analyze_story_empty():
    analysis = analyze_story([], MockLLM())
    assert analysis.events == [] and analysis.character_book == []


class _WindowLLM(LLMAdapter):
    """记录每次收到的前情摘要，返回随调用递增的事件，用于验证滑窗携带。"""

    plugin_id = "fake-window"

    def __init__(self):
        self.calls = []
        self.n = 0

    def complete(self, prompt: str, schema: dict | None = None) -> str:
        self.n += 1
        self.calls.append(prompt)
        return json.dumps(
            {
                "events": [{"chapter_id": f"w{self.n}", "summary": f"事件{self.n}"}],
                "character_book": [{"name": "阿灯", "notes": f"第{self.n}次"}],
                "carry_summary": f"摘要{self.n}",
            },
            ensure_ascii=False,
        )


def test_analyze_story_windowing_carries_summary():
    chapters = [Chapter(id=f"ch{i}", title=f"第{i}章", text="字" * 100, index=i) for i in range(4)]
    llm = _WindowLLM()
    analysis = analyze_story(chapters, llm, window_chars=250)
    assert llm.n == 2  # 4 章 / 每窗 2 章
    assert [e.summary for e in analysis.events] == ["事件1", "事件2"]
    # 第二窗的提示词应携带第一窗产出的前情摘要
    assert "摘要1" in llm.calls[1]
    assert analysis.character_book[0].notes == "第2次"  # 角色簿按名合并取最新