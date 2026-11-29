"""S0 导入解析（M2.2）：小说 txt/epub → 章节列表。

纯函数、确定性：txt 按章节标题切分（中文数字/阿拉伯数字/英文 Chapter），
epub 按 OPF spine 顺序提取 XHTML 文本。漫画 cbz/zip 切格入口留待后续里程碑。
"""
from __future__ import annotations

import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

from .models import Chapter

_HEADING = re.compile(
    r"^[ \t]*(?:第[0-9一二三四五六七八九十百千零两]+[章回节卷集篇]|序章|楔子|引子|尾声|Chapter[ \t]+\d+)[^\n]*",
    re.MULTILINE | re.IGNORECASE,
)


def parse_txt(text: str) -> list[Chapter]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    matches = list(_HEADING.finditer(normalized))
    if not matches:
        body = normalized.strip()
        return [Chapter(id="ch1", title="全文", text=body, index=0)] if body else []

    blocks: list[tuple[str, str]] = []
    preamble = normalized[: matches[0].start()].strip()
    if preamble:
        blocks.append(("前言", preamble))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(normalized)
        block = normalized[m.start() : end]
        heading = m.group(0).strip()
        body = block[len(m.group(0)) :].strip()
        blocks.append((heading, body))
    return [
        Chapter(id=f"ch{i + 1}", title=title, text=body, index=i)
        for i, (title, body) in enumerate(blocks)
    ]


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self.h1 = ""
        self._skip = 0
        self._in_title = False
        self._in_heading = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in ("h1", "h2"):
            self._in_heading = True
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "section"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag in ("h1", "h2"):
            self._in_heading = False
        if tag in ("p", "div", "li", "h1", "h2", "h3", "section"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title += data
        if self._in_heading:
            self.h1 += data
        self.parts.append(data)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _findall_local(elem, name: str) -> list:
    return [e for e in elem.iter() if _local(e.tag) == name]


def parse_epub(path: Path | str) -> list[Chapter]:
    with zipfile.ZipFile(Path(path)) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        rootfiles = _findall_local(container, "rootfile")
        if not rootfiles:
            return []
        opf_path = rootfiles[0].attrib["full-path"]
        opf = ET.fromstring(z.read(opf_path))
        manifest = {
            item.attrib["id"]: item.attrib["href"]
            for item in _findall_local(opf, "item")
            if item.attrib.get("id") and item.attrib.get("href")
        }
        spine = [ref.attrib.get("idref") for ref in _findall_local(opf, "itemref")]
        base = posixpath.dirname(opf_path)

        chapters: list[Chapter] = []
        for idref in spine:
            href = manifest.get(idref)
            if not href:
                continue
            full = posixpath.normpath(posixpath.join(base, href)) if base else href
            try:
                raw = z.read(full)
            except KeyError:
                continue
            ext = _TextExtractor()
            ext.feed(raw.decode("utf-8", errors="replace"))
            text = "".join(ext.parts)
            text = re.sub(r"[ \t]+\n", "\n", text)
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            if not text:
                continue
            title = (ext.h1 or ext.title or f"章节 {len(chapters) + 1}").strip()
            chapters.append(
                Chapter(id=f"ch{len(chapters) + 1}", title=title, text=text, index=len(chapters))
            )
        return chapters