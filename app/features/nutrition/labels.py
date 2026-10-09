"""食物顯示文字的純函式：不依賴資料庫層，schema 與 service 都可以安全匯入。"""

from collections.abc import Sequence


def build_source_label(vendor_names: Sequence[str], brand: str | None) -> str | None:
    """統一的來源顯示文字。

    0 家：僅品牌；1 家：與品牌相同則只顯示一個，否則 `廠商｜品牌`；
    2 家：`甲、乙｜品牌`；3 家以上：`甲、乙 等N家｜品牌`；品牌為空則省略 `｜品牌`。
    """
    names = list(dict.fromkeys(name for name in vendor_names if name))
    if not names:
        return brand or None
    if len(names) == 1 and brand and brand.lower() == names[0].lower():
        return names[0]
    shown = "、".join(names[:2]) + (f" 等{len(names)}家" if len(names) > 2 else "")
    return f"{shown}｜{brand}" if brand else shown
