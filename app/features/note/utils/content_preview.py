"""筆記內容摘要／封面圖解析（私人列表與公開 use case 共用）。"""

from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal

from app.features.note.constants import (
    NOTE_CONTENT_PREVIEW_MAX_CHARS,
    NOTE_COVER_IMAGE_URL_MAX_CHARS,
    NOTE_LIST_CONTENT_SCAN_MAX_CHARS,
)

_MARKDOWN_SYNTAX = frozenset("#*`>_-")
_ScannerState = Literal["normal", "label", "expect_url", "url"]
_CandidateKind = Literal["image", "link"]
_HIDDEN_HTML_TAGS = frozenset({"script", "style", "template"})
_BLOCK_HTML_TAGS = frozenset({"br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "p", "tr"})


@dataclass(frozen=True, slots=True)
class NoteContentSummary:
    content_preview: str
    cover_image_url: str | None


class _VisibleHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chars: list[str] = []
        self._hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in _HIDDEN_HTML_TAGS:
            self._hidden_depth += 1
        elif tag in _BLOCK_HTML_TAGS:
            self._add_separator()

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag in _BLOCK_HTML_TAGS:
            self._add_separator()

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN_HTML_TAGS:
            self._hidden_depth = max(0, self._hidden_depth - 1)
        elif tag in _BLOCK_HTML_TAGS:
            self._add_separator()

    def handle_data(self, data: str) -> None:
        if self._hidden_depth == 0:
            self._add_text(data)

    def render(self) -> str:
        return "".join(self._chars).strip()

    def _add_text(self, value: str) -> None:
        for char in value:
            normalized = " " if char.isspace() else char
            if normalized == " " and (not self._chars or self._chars[-1] == " "):
                continue
            if len(self._chars) >= NOTE_LIST_CONTENT_SCAN_MAX_CHARS:
                return
            self._chars.append(normalized)

    def _add_separator(self) -> None:
        if self._chars and self._chars[-1] != " ":
            self._chars.append(" ")


class _PreviewBuffer:
    def __init__(self, *, started: bool = False) -> None:
        self._chars: list[str] = []
        self._started = started

    @property
    def started(self) -> bool:
        return self._started

    @property
    def chars(self) -> list[str]:
        return self._chars

    def add(self, char: str) -> None:
        if len(self._chars) >= NOTE_CONTENT_PREVIEW_MAX_CHARS or char in _MARKDOWN_SYNTAX:
            return
        if not self._started and char.isspace():
            return
        self._started = True
        self._chars.append(char)

    def extend(self, chars: list[str]) -> None:
        for char in chars:
            self.add(char)

    def render(self) -> str:
        return "".join(self._chars).rstrip()


class _ContentSummaryScanner:
    def __init__(self) -> None:
        self._preview = _PreviewBuffer()
        self._state: _ScannerState = "normal"
        self._kind: _CandidateKind | None = None
        self._candidate_preview: _PreviewBuffer | None = None
        self._url_chars: list[str] = []
        self._url_overflow = False
        self._cover_resolved = False
        self._cover_image_url: str | None = None

    def scan(self, content: str) -> NoteContentSummary:
        index = 0
        while index < len(content):
            char = content[index]
            if self._state == "normal":
                if content.startswith("![", index):
                    self._start_candidate("image", "![")
                    index += 2
                    continue
                if char == "[":
                    self._start_candidate("link", "[")
                    index += 1
                    continue
                self._preview.add(char)
                index += 1
                continue
            if self._state == "label":
                self._add_candidate_char(char)
                self._state = "expect_url" if char == "]" else "label"
                index += 1
                continue
            if self._state == "expect_url":
                if char == "(":
                    self._add_candidate_char(char)
                    self._state = "url"
                    index += 1
                    continue
                self._flush_candidate()
                continue
            self._add_candidate_char(char)
            if char == ")":
                self._finish_candidate()
            else:
                self._collect_url_char(char)
            index += 1
        if self._state != "normal":
            self._flush_candidate()
        return NoteContentSummary(
            content_preview=self._preview.render(),
            cover_image_url=self._cover_image_url,
        )

    def _start_candidate(self, kind: _CandidateKind, prefix: str) -> None:
        self._state = "label"
        self._kind = kind
        self._candidate_preview = _PreviewBuffer(started=self._preview.started)
        for char in prefix:
            self._candidate_preview.add(char)

    def _add_candidate_char(self, char: str) -> None:
        if self._candidate_preview is not None:
            self._candidate_preview.add(char)

    def _collect_url_char(self, char: str) -> None:
        if len(self._url_chars) < NOTE_COVER_IMAGE_URL_MAX_CHARS:
            self._url_chars.append(char)
            return
        self._url_overflow = True

    def _flush_candidate(self) -> None:
        if self._candidate_preview is not None:
            self._preview.extend(self._candidate_preview.chars)
        self._reset_candidate()

    def _finish_candidate(self) -> None:
        if self._kind == "image" and not self._cover_resolved:
            self._cover_resolved = True
            if not self._url_overflow:
                self._cover_image_url = "".join(self._url_chars)
        self._reset_candidate()

    def _reset_candidate(self) -> None:
        self._state = "normal"
        self._kind = None
        self._candidate_preview = None
        self._url_chars = []
        self._url_overflow = False


def build_note_content_summary(content: str) -> NoteContentSummary:
    """有界解析HTML可見文字，再產生Markdown摘要與第一張圖片URL。"""
    if not content:
        return NoteContentSummary(content_preview="", cover_image_url=None)
    parser = _VisibleHtmlParser()
    parser.feed(content[:NOTE_LIST_CONTENT_SCAN_MAX_CHARS])
    parser.close()
    return _ContentSummaryScanner().scan(parser.render())


def build_content_preview(content: str) -> str:
    """從Markdown內文提取最長80字的純文字摘要。"""
    return build_note_content_summary(content).content_preview


def extract_cover_image_url(content: str) -> str | None:
    """解析內文第一張Markdown圖片URL。"""
    return build_note_content_summary(content).cover_image_url
