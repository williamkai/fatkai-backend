from enum import StrEnum

ORIGINAL_FILENAME_MAX_LENGTH = 255
PURPOSE_MAX_LENGTH = 20


class FileBoundStatus(StrEnum):
    """Admin 檔案列表的綁定狀態篩選值（對應 `bound_status` 查詢參數）。"""

    ALL = "all"  # 全部，不加限制
    BOUND = "bound"  # 已被任一 feature 引用
    ORPHAN = "orphan"  # 沒有任何引用且非素材庫
    LIBRARY = "library"  # 素材庫永久資產
