"""LIKE／ILIKE 搜尋用的純字串工具。"""

LIKE_ESCAPE_CHAR = "\\"


def escape_like(keyword: str) -> str:
    """跳脫 LIKE 萬用字元（% 與 _），使用者輸入只會被當成字面文字。

    呼叫端必須在 `ilike(pattern, escape=LIKE_ESCAPE_CHAR)` 指定同一個跳脫字元。
    """
    escaped = keyword.replace(LIKE_ESCAPE_CHAR, LIKE_ESCAPE_CHAR * 2)
    escaped = escaped.replace("%", f"{LIKE_ESCAPE_CHAR}%")
    return escaped.replace("_", f"{LIKE_ESCAPE_CHAR}_")
