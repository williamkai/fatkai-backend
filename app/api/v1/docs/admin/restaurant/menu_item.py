from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import BusinessError, ConflictError, FileStorageError, NotFoundError

_NOT_FOUND = doc_from_exc(NotFoundError, description="找不到菜色", examples={"不存在": "菜色不存在或已刪除"})
_DUPLICATE_NAME = doc_from_exc(ConflictError, description="名稱重複", examples={"重複": "已有同名菜色"})

LIST_SUMMARY = "[Admin] 查詢菜色"
LIST_DESC = """
分頁列出 Menu Item（含停用，不含已刪除）。`keyword` 比對名稱且不分大小寫，空字串視同未帶；
`sort_by` 同值時依 `id` 以相同方向排序。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

GET_SUMMARY = "[Admin] 取得單一菜色"
GET_DESC = """
取得單一 Menu Item；已刪除的回 404。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _NOT_FOUND
)

CREATE_SUMMARY = "[Admin] 建立菜色"
CREATE_DESC = """
建立 Menu Item。價格為整數元；營養素為每份數值，超過欄位小數位時四捨五入
（熱量 1 位、蛋白質／脂肪／碳水 2 位、鈉整數）。名稱不分大小寫不可與未刪除者重複。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _DUPLICATE_NAME
)

PATCH_SUMMARY = "[Admin] 更新菜色"
PATCH_DESC = """
部分修改 Menu Item，只送要改的欄位；只有 `description` 可設為 `null`（清空），其他欄位送 `null` 回 422。
修改價格或營養素不影響既有 Order（結帳時快照）。停用後不可再加入訂購餐次，已加入者不受影響。
"""
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _NOT_FOUND | _DUPLICATE_NAME
)

PATCH_IMAGE_SUMMARY = "[Admin] 設定菜色代表圖片"
PATCH_IMAGE_DESC = """
以 multipart/form-data 的必填 `file` 上傳 Menu Item 代表圖片。支援 JPG／PNG／GIF／WebP，單檔最大 10 MB，
依檔案內容判斷格式；內容須與宣告的格式一致。超過 50 MB 的請求會被 nginx 以 413 擋下（非 JSON）。

首次上傳建立新的檔案記錄；替換時保留 FileResource ID、產生新網址，成功後才刪除舊檔。
兩者都更新菜色的 `updated_at`，預設排序下會移至列表最前面；同一道菜的上傳依序處理。
停用中的菜色可上傳，已刪除的回 404。上傳失敗保留原圖且不留下新檔案。
不提供移除圖片、素材庫選圖或外部網址；圖片不屬於 Order Item 快照，替換不影響既有訂單。
已軟刪除的菜色圖片仍算使用中，不列為孤兒，也不能單獨刪除。
"""
PATCH_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(
        BusinessError,
        description="圖片或檔案名稱不符合規則",
        examples={
            "格式不符": "檔案內容不是有效的圖片格式",
            "格式不一致": "檔案內容與宣告的格式不一致",
            "超過大小": "檔案大小超過限制（最大 10 MB）",
            "缺少檔名": "無效的檔案，缺少檔案名稱",
            "檔名過長": "檔案名稱不可超過255字元",
            "控制字元": "檔案名稱不可包含控制字元",
        },
    )
    | doc_from_exc(FileStorageError, description="檔案儲存服務暫時無法使用"),
)

DELETE_SUMMARY = "[Admin] 刪除菜色"
DELETE_DESC = """
軟刪除 Menu Item；仍被今天或之後、未取消且未刪除的訂購餐次使用時回 409，請改為停用。
刪除後列表與單筆查詢都看不到，名稱可再使用；過去或已取消餐次的菜色列表仍會列出，並標示已刪除。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(
        ConflictError,
        description="菜色仍被訂購餐次使用",
        examples={"仍被使用": "仍有訂購餐次使用此菜色，無法刪除；請改為停用"},
    ),
)
