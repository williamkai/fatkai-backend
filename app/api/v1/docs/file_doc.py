# app/api/v1/docs/file_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import BusinessError, FileStorageError, NotFoundError, RateLimitError

# =========================================
#  Upload API (上傳檔案)
# =========================================
UPLOAD_SUMMARY = "上傳圖片檔案"
UPLOAD_DESC = """
## 功能說明
上傳圖片並將其保存至伺服器。支援 JPG, PNG, GIF, WEBP, AVIF 格式（AVIF 含動圖）。
成功上傳後，將回傳一組對外的公開 `url`。

## 💡 使用情境
前端編輯器（如 Markdown 或富文本）攔截圖片上傳事件，呼叫此 API 後，
將拿到的 `url` 直接插入至編輯器內容中，例如：`![圖片標題](回傳的URL)`。

## 參數限制
- 檔案必須為圖片格式。
- 圖片檔案本體最大 **10 MB**，超過回 400。
  （此為應用層上限；反向代理另有較寬的整體 request body 上限，含 multipart 額外資料。）
- 原始檔名必須為1至255字元，且不得包含控制字元；驗證失敗時不會寫入磁碟或資料庫。

## 模組權限
- 須持有 **FILES** 模組（管理員免檢）。
- 筆記貼圖為跨模組依賴：寫筆記要 NOTE，上傳圖片要 FILES；由前端揭露，不在此 endpoint 放寬為 NOTE。
"""
# 包含 401, 403, 422 以及 格式錯誤的 400 (BusinessError)
UPLOAD_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | PERMISSION_ERROR_403
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="檔名、大小或圖片格式不符",
        examples={
            "缺少檔名": "無效的檔案，缺少檔案名稱",
            "檔名過長": "檔案名稱不可超過255字元",
            "檔名含控制字元": "檔案名稱不可包含控制字元",
            "格式不符": "檔案內容不是有效的圖片格式",
            "型別不一致": "檔案內容與宣告的格式不一致",
            "檔案過大": "檔案大小超過限制（最大 10 MB）",
        },
    )
    | doc_from_exc(RateLimitError, description="上傳次數超過限制")
    | doc_from_exc(FileStorageError, description="檔案儲存服務暫時無法使用，或 FILES 模組維護中"),
)


# =========================================
#  Serve API (讀取/顯示圖片)
# =========================================
SERVE_SUMMARY = "[公開] 讀取/顯示圖片"
SERVE_DESC = """
## 功能說明
透過 UUID 檔名讀取並回傳實體圖片檔案。

## 💡 隱晦式安全 (Security by Obscurity)
此 API **不需攜帶 Token**，以便前端 `<img>` 標籤能直接無縫渲染。
安全性由 32 位數的隨機 UUID 檔名來保證，無法被輕易猜解或列舉。
"""
# 因為是公開的，所以沒有 401/403，只有 404
SERVE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="檔案不存在", examples={"找不到圖片": "找不到該圖片檔案"}),
)
