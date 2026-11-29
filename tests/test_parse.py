"""S0 解析单测（M2.2）：txt 章节切分 + epub 章节提取（纯函数，确定性）。"""
import zipfile

import pytest

from inkreel.core.models import Chapter
from inkreel.core.parse import parse_epub, parse_txt


def test_parse_txt_splits_chapters():
    text = "第一章 雪夜\n少年独行。\n第二章 灯下\n守灯人浮现。\n第三章 决意\n奔向钟楼。"
    chapters = parse_txt(text)
    assert [c.title for c in chapters] == ["第一章 雪夜", "第二章 灯下", "第三章 决意"]
    assert [c.index for c in chapters] == [0, 1, 2]
    assert chapters[0].text == "少年独行。"
    assert chapters[1].text == "守灯人浮现。"
    assert chapters[0].id == "ch1"


def test_parse_txt_chinese_numerals():
    text = "第一百二十三章 远行\n正文甲。\n第两百章 归来\n正文乙。"
    chapters = parse_txt(text)
    assert len(chapters) == 2
    assert chapters[0].title == "第一百二十三章 远行"
    assert chapters[0].text == "正文甲。"


def test_parse_txt_arabic_and_english():
    text = "第1章 起点\n甲。\nChapter 2 Start\n乙。"
    chapters = parse_txt(text)
    assert len(chapters) == 2
    assert chapters[1].text == "乙。"


def test_parse_txt_no_markers_single_chapter():
    chapters = parse_txt("这是一段没有章节标记的短文。")
    assert len(chapters) == 1
    assert chapters[0].title == "全文"
    assert chapters[0].text == "这是一段没有章节标记的短文。"


def test_parse_txt_empty():
    assert parse_txt("") == []
    assert parse_txt("   \n  ") == []


def test_parse_txt_preamble_captured():
    text = "书名：雪夜灯客\n作者：佚名\n第一章 雪夜\n正文。"
    chapters = parse_txt(text)
    assert chapters[0].title == "前言"
    assert "书名" in chapters[0].text
    assert chapters[1].title == "第一章 雪夜"
    assert chapters[1].text == "正文。"


def test_parse_txt_crlf_normalized():
    text = "第一章 甲\r\n正文一。\r\n第二章 乙\r\n正文二。"
    chapters = parse_txt(text)
    assert len(chapters) == 2
    assert chapters[0].text == "正文一。"


def _build_epub(path):
    container = (
        '<?xml version="1.0"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    opf = (
        '<?xml version="1.0"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        '<manifest>'
        '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/>'
        '</manifest>'
        '<spine><itemref idref="c1"/><itemref idref="c2"/></spine>'
        '</package>'
    )
    c1 = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章 雪夜</title></head>'
        '<body><h1>第一章 雪夜</h1><p>少年阿灯在雪巷里捡到一盏纸灯。</p></body></html>'
    )
    c2 = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第二章 灯下</title></head>'
        '<body><h1>第二章 灯下</h1><p>守灯人自灯影中浮现。</p><p>二人对视。</p></body></html>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/c1.xhtml", c1)
        z.writestr("OEBPS/c2.xhtml", c2)


def test_parse_epub_extracts_chapters_in_spine_order(tmp_path):
    epub = tmp_path / "book.epub"
    _build_epub(epub)
    chapters = parse_epub(epub)
    assert len(chapters) == 2
    assert chapters[0].title == "第一章 雪夜"
    assert "少年阿灯在雪巷里捡到一盏纸灯。" in chapters[0].text
    assert chapters[1].title == "第二章 灯下"
    assert "二人对视。" in chapters[1].text
    assert [c.index for c in chapters] == [0, 1]


def test_chapter_dataclass_defaults():
    c = Chapter(id="ch1", title="t", text="body", index=0)
    assert c.id == "ch1" and c.index == 0