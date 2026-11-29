"""S2 剧本 + S3 分镜分批生成单测（M2.4）：LLM 契约 + 外置提示词，mock 可测。"""
import json

import pytest

from inkreel.adapters.base import LLMAdapter
from inkreel.core.models import CharacterProfile, Event, Shot, StoryAnalysis
from inkreel.core.screenplay import (
    format_character_book,
    format_events,
    generate_script,
    generate_storyboard,
    parse_shots,
    split_scenes,
)
from inkreel.plugins.mock import MockLLM


def test_format_events_renders_table():
    events = [
        Event(
            chapter_id="ch1",
            summary="阿灯捡灯",
            characters=["阿灯"],
            thread="主线",
            emotion="好奇",
            est_duration=40,
        )
    ]
    text = format_events(events)
    assert "阿灯捡灯" in text and "阿灯" in text and "ch1" in text


def test_format_events_empty_placeholder():
    assert format_events([]).strip()


def test_format_character_book_renders():
    book = [CharacterProfile(name="阿灯", appearance="少年", relations="主角", notes="提灯")]
    text = format_character_book(book)
    assert "阿灯" in text and "少年" in text and "主角" in text


def test_generate_script_with_mock():
    analysis = StoryAnalysis(
        events=[Event(chapter_id="ch1", summary="阿灯捡灯")],
        character_book=[CharacterProfile(name="阿灯")],
    )
    script = generate_script(analysis, MockLLM())
    assert isinstance(script, str) and script.strip()
    assert "mock剧本" in script


_SHOTS_JSON = json.dumps(
    [
        {
            "id": "sh1",
            "scene_id": "sc1",
            "description": "雪巷远景",
            "dialogue": ["亮着"],
            "emotion": "calm",
            "camera": "wide",
            "duration": 0,
            "characters": ["阿灯"],
        },
        {
            "id": "sh2",
            "scene_id": "sc1",
            "description": "纸灯特写",
            "dialogue": [],
            "emotion": "wonder",
            "camera": "closeup",
            "duration": 5,
            "characters": ["阿灯"],
        },
    ],
    ensure_ascii=False,
)


def test_parse_shots_valid():
    shots = parse_shots(_SHOTS_JSON)
    assert len(shots) == 2
    assert isinstance(shots[0], Shot)
    assert shots[0].description == "雪巷远景"
    assert shots[1].duration == 5
    assert shots[0].characters == ["阿灯"]


def test_parse_shots_tolerates_missing_fields():
    shots = parse_shots('[{"description": "只有描述"}]')
    assert shots[0].id == "" and shots[0].dialogue == [] and shots[0].duration == 0


def test_parse_shots_invalid_raises():
    with pytest.raises(ValueError):
        parse_shots("不是 JSON")
    with pytest.raises(ValueError):
        parse_shots('{"对象而非数组": 1}')


def test_split_scenes_by_heading():
    script = "第1场 · 雪巷 · 夜\n阿灯独行。\n第2场 · 钟楼 · 夜\n守灯人浮现。"
    scenes = split_scenes(script)
    assert len(scenes) == 2
    assert scenes[0].startswith("第1场")
    assert "守灯人" in scenes[1]


def test_split_scenes_no_heading_single_batch():
    assert split_scenes("一段没有场标的剧本。") == ["一段没有场标的剧本。"]


def test_split_scenes_empty():
    assert split_scenes("   ") == []


def test_generate_storyboard_single_batch_with_mock():
    script = "第1场 · 雪巷 · 夜\n阿灯独行。"
    shots = generate_storyboard(script, [CharacterProfile(name="阿灯")], MockLLM())
    assert len(shots) == 3  # mock 每批返回 3 镜头
    assert [s.id for s in shots] == ["sh1", "sh2", "sh3"]


def test_generate_storyboard_empty_script():
    assert generate_storyboard("", [], MockLLM()) == []


class _BatchLLM(LLMAdapter):
    """记录每批提示词，返回与批号绑定的镜头，用于验证分批携带与全局重排。"""

    plugin_id = "fake-batch"

    def __init__(self):
        self.calls = []
        self.n = 0

    def complete(self, prompt: str, schema: dict | None = None) -> str:
        self.n += 1
        self.calls.append(prompt)
        return json.dumps(
            [
                {
                    "id": "sh1",
                    "scene_id": f"sc{self.n}",
                    "description": f"批{self.n}镜头",
                    "characters": ["阿灯"],
                }
            ],
            ensure_ascii=False,
        )


def test_generate_storyboard_batches_and_carries():
    script = "\n".join(f"第{i}场 · 场景{i} · 夜\n剧情{i}。" for i in range(1, 5))  # 4 场
    llm = _BatchLLM()
    shots = generate_storyboard(script, [CharacterProfile(name="阿灯")], llm, batch_size=2)
    assert llm.n == 2  # 4 场 / 每批 2 场
    assert len(shots) == 2
    assert [s.id for s in shots] == ["sh1", "sh2"]  # 跨批全局重排去重
    assert "批1镜头" in llm.calls[1]  # 第二批携带第一批摘要
    assert "阿灯" in llm.calls[0] and "阿灯" in llm.calls[1]  # 角色簿锚点注入每批