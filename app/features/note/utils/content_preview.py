"""筆記內容摘要／封面圖解析（私人列表與公開 use case 共用）。"""

import re

_CONTENT_PREVIEW_MAX_LEN = 80


def build_content_preview(content: str) -> str:
    """從 Markdown 內文提取純文字摘要。"""
    if not content:
        return ""
    text = re.sub(r"!\[.*?\]\(.*?\)", "", content)
    text = re.sub(r"\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"[#*`>_\-]", "", text)
    return text.strip()[:_CONTENT_PREVIEW_MAX_LEN]


def extract_cover_image_url(content: str) -> str | None:
    """解析內文第一張 Markdown 圖片 URL。"""
    if not content:
        return None
    match = re.search(r"!\[.*?\]\((.*?)\)", content)
    return match.group(1) if match else None
