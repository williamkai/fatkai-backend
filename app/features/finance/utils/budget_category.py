"""預算分類 rollup 純函式（無 DB）。"""

from app.core.exceptions import BusinessError


def build_budget_category_rollup_ids(
    category_id: int,
    child_ids_by_parent: dict[int, list[int]],
) -> list[int]:
    """預算摘要用：父分類展開為 [parent, ...children]；葉子分類維持 [category_id]。"""
    child_ids = child_ids_by_parent.get(category_id, [])
    if not child_ids:
        return [category_id]
    return [category_id, *child_ids]


def assert_no_overlapping_budget_categories(
    category_ids: list[int],
    child_ids_by_parent: dict[int, list[int]],
) -> None:
    """同一預算不可同時綁定父分類與其直接子分類（避免摘要總計重複計算）。"""
    id_set = set(category_ids)
    child_to_parent: dict[int, int] = {
        child_id: parent_id for parent_id, children in child_ids_by_parent.items() for child_id in children
    }
    for category_id in category_ids:
        parent_id = child_to_parent.get(category_id)
        if parent_id is not None and parent_id in id_set:
            msg = "同一預算不可同時設定父分類與其子分類"
            raise BusinessError(message=msg)
        for child_id in child_ids_by_parent.get(category_id, []):
            if child_id in id_set:
                msg = "同一預算不可同時設定父分類與其子分類"
                raise BusinessError(message=msg)
