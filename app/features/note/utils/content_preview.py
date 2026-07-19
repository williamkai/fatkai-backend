"""筆記內容摘要／封面圖解析（私人列表與公開 use case 共用）。"""

from dataclasses import dataclass
from typing import Literal

from app.features.note.constants import (
    NOTE_CONTENT_PREVIEW_MAX_CHARS,
    NOTE_COVER_IMAGE_URL_MAX_CHARS,
)

_MARKDOWN_SYNTAX = frozenset("#*`>_-")
_ScannerState = Literal["normal", "label", "expect_url", "url"]
_CandidateKind = Literal["image", "link"]


@dataclass(frozen=True, slots=True)
class NoteContentSummary:
    content_preview: str
    cover_image_url: str | None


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
    """單次線性掃描產生列表摘要與第一張Markdown圖片URL。"""
    if not content:
        return NoteContentSummary(content_preview="", cover_image_url=None)
    return _ContentSummaryScanner().scan(content)


def build_content_preview(content: str) -> str:
    """從Markdown內文提取最長80字的純文字摘要。"""
    return build_note_content_summary(content).content_preview


def extract_cover_image_url(content: str) -> str | None:
    """解析內文第一張Markdown圖片URL。"""
    return build_note_content_summary(content).cover_image_url
