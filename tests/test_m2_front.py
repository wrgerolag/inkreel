"""M2 验收：真实小说文本经共享前段 S0~S3 产出结构化分镜 JSON（引擎可 mock）。

S0 章节来自对输入文本的真实确定性解析；S1/S2/S3 经 LLM 契约（此处 mock）产出
事件表/角色簿/剧本/结构化分镜，分镜落盘为合法 JSON 数组、镜头 ID 全局唯一。
"""
import json
from pathlib import Path

from inkreel.core.session import ProjectSession

NOVEL = (
    "第一章 雪夜\n少年阿灯在雪巷里捡到一盏会呼吸的纸灯。\n"
    "第二章 守灯人\n灯里住着前朝守灯人，他说灯灭了夜就没有尽头。\n"
    "第三章 钟楼\n阿灯决定在天亮前把灯送回城北钟楼。"
)


def front_session(registry, store, mode="comic"):
    return ProjectSession("p1", NOVEL, mode, registry, store)


def drive_front(s):
    for _ in range(4):                 # S0/S1/S2/S3
        s.run_current()
        s.lock()


def test_s0_parses_real_chapters(registry, store):
    s = front_session(registry, store)
    snap = s.run_current()
    chapters = snap["preview"]["chapters"]
    assert [c["title"] for c in chapters] == ["第一章 雪夜", "第二章 守灯人", "第三章 钟楼"]
    assert all(c["chars"] > 0 for c in chapters)


def test_s1_produces_events_and_character_book(registry, store):
    s = front_session(registry, store)
    s.run_current()
    s.lock()
    pv = s.run_current()["preview"]    # S1
    assert len(pv["events"]) >= 1
    assert {"chapter_id", "summary", "characters"} <= set(pv["events"][0])
    assert len(pv["character_book"]) >= 1
    assert {"name", "appearance", "relations", "notes"} <= set(pv["character_book"][0])


def test_s3_produces_structured_storyboard_json(registry, store):
    s = front_session(registry, store)
    drive_front(s)
    shots = s.snapshot()["preview"]["shots"]
    assert len(shots) > 0
    assert {"id", "description", "dialogue", "duration"} <= set(shots[0])
    assert all(sh["duration"] == 0 for sh in shots)        # 分格 = duration 0
    assert len({sh["id"] for sh in shots}) == len(shots)   # 镜头 ID 全局唯一
    art = s.versions["S3"][-1].artifacts[0]
    data = json.loads(Path(art.path).read_text(encoding="utf-8"))
    assert isinstance(data, list) and len(data) == len(shots)
    assert {"id", "scene_id", "description", "characters"} <= set(data[0])


def test_video_front_same_storyboard(registry, store):
    s = front_session(registry, store, mode="video")
    assert [st.id for st in s.steps][:4] == ["S0", "S1", "S2", "S3"]
    drive_front(s)
    assert len(s.snapshot()["preview"]["shots"]) > 0