import re

from app.core.config import settings
from app.features.note.constants import NOTE_ATTACHMENT_MAX_ITEMS

_NOTE_FILE_URL_PATTERN = re.compile(rf"({settings.API_V1_STR}/files/public/[\w.-]+)")


def extract_note_file_urls(content: str) -> list[str]:
    """依首次出現順序解析並去重本站檔案 URL。"""
    if not content:
        return []
    return list(dict.fromkeys(_NOTE_FILE_URL_PATTERN.findall(content)))


def ensure_note_attachment_limit(content: str) -> str:
    """限制單篇Note可建立的唯一File attachment數量。"""
    if len(extract_note_file_urls(content)) > NOTE_ATTACHMENT_MAX_ITEMS:
        raise ValueError(f"本站檔案 URL 最多 {NOTE_ATTACHMENT_MAX_ITEMS} 個")
    return content
