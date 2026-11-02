from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import AccessDeniedError, BusinessError, FileStorageError, NotFoundError

# =========================================
#  List API (列出所有檔案)
# =========================================
LIST_SUMMARY = "[Admin] 列出所有上傳檔案（分頁）"
LIST_DESC = """
## 功能說明
Admin 分頁列出系統內上傳的圖片檔案，含綁定狀態。

## 查詢參數
- `page` / `per_page`：分頁（`per_page` 最大 100）
- `bound_status`：`all`（預設，全部）、`bound`（已引用）、`orphan`（孤兒）、`library`（素材庫）
- `keyword`：原始檔名關鍵字，不分大小寫的部分比對
- `media_type`：`image` 或 `video`，依 MIME 大類篩選

## 回應格式
`PageResponseSchema`：`data.items` 為當頁檔案；`data.total` 依篩選條件為對應總筆數。

## 欄位說明
- `is_bound = true`：被筆記附件表、食物、運動項目、約會地點圖片、圖片轉換 Job（來源／結果圖）或餐廳菜色引用
- `is_bound = false`：未被任何內容引用
- `purpose = library`：素材庫永久資產，即使 `is_bound = false` 也不會被孤兒清除
- `purpose = attachment`：一般附件，未被引用即為孤兒
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422,
)

# =========================================
#  Delete API (刪除單一檔案)
# =========================================
DELETE_SUMMARY = "[Admin] 刪除單一檔案"
DELETE_DESC = """
## 功能說明
Admin 刪除系統內指定 ID 的圖片檔案（磁碟 + 資料庫），不限上傳者。

## 限制
- 只能刪除**未被使用**的檔案（`is_bound = false`）
- 若圖片仍嵌入在筆記或其他資源中，請先將圖片從內容移除後再刪除

## 素材庫檔案注意事項
`purpose = library` 的檔案不綁定任何內容，系統無從得知它的網址被寫在哪裡，
因此可以直接刪除，但刪除後所有手動引用該網址的位置都會變成死連結。

## 磁碟刪除失敗
先刪資料庫再刪磁碟檔案。回傳 `true` 代表資料庫紀錄已刪除；若之後磁碟檔案刪除失敗（例如權限問題），
仍回 `true`，殘留檔案會記錄在伺服器 warning log（`delete_from_disk`），需人工比對清理。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到檔案", examples={"找不到": "找不到該檔案，或無權限刪除"})
    | doc_from_exc(
        AccessDeniedError,
        description="需要Admin權限；或檔案仍在使用中（本應是狀態衝突，但沿用 403 回報，前端以訊息區分）",
        examples={
            "非Admin": "權限不足：需要管理員權限",
            "使用中": "此檔案仍被使用中，請先從內容中移除後再刪除",
        },
    ),
)

# =========================================
#  Purge Orphans API (清除孤兒檔案)
# =========================================
PURGE_ORPHANS_SUMMARY = "[Admin] 清除所有孤兒檔案"
PURGE_ORPHANS_DESC = """
## 功能說明
Admin 一次刪除系統內所有 User 中，建立時間已**嚴格超過 24 小時**的未使用孤兒圖片（磁碟 + 資料庫）。

孤兒定義：`purpose = attachment` 且未被 `note_file_attachments`、食物 `image_file_id`、運動 `image_file_id`、
約會地點 `image_file_id`、圖片轉換 Job（來源／結果圖）、餐廳菜色 `image_file_id` 任一引用（包含已軟刪除的菜色）。

`purpose = library` 的素材庫資產本來就不綁定任何內容，一律排除在清除範圍外。

剛好 24 小時或較新的檔案不會被批次清除，讓上傳後的內容儲存流程有固定 grace period。
若要立即刪除誤傳且未被引用的檔案，請使用單一檔案刪除 API。

## 使用情境
- 上傳後卻未嵌入任何內容的圖片
- 從筆記中刪除後不再被引用的圖片

## 回傳
- `deleted_count`：已從資料庫刪除的檔案數量。
- `failed_files`：資料庫已刪除、但磁碟檔案刪除失敗的 URL。單一檔案失敗不會中止其他檔案；
  這些殘檔不會再被 purge 選到，需人工清理（伺服器 warning log 也有記錄）。
"""
PURGE_ORPHANS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES,
)


# =========================================
#  Upload API (上傳素材庫檔案)
# =========================================
UPLOAD_SUMMARY = "[Admin] 上傳素材庫檔案"
UPLOAD_DESC = """
## 功能說明
Admin 上傳可重複取用的靜態素材（`purpose = library`），不綁定任何功能內容。
上傳後即可在檔案管理頁複製網址，供任何地方手動引用。

## 支援格式與大小
| 類型 | 格式 | 上限 |
|---|---|---|
| 圖片 | JPG / PNG / GIF / WebP | 10 MB |
| 影片 | MP4 / WebM | 200 MB |

型別一律以檔頭 magic bytes 判定，不信任 client 宣告的檔名與 Content-Type。
`.mov` 等與 MP4 共用容器但 brand 不符的檔案會被拒絕。

## 與 `POST /v1/files/upload` 的差異
| 項目 | `/v1/files/upload` | 本端點 |
|---|---|---|
| 權限 | 登入 + `FILES` 模組 | Admin |
| 可接受型別 | 僅圖片 | 圖片 + 影片 |
| `purpose` | `attachment` | `library` |
| 孤兒清除 | 未被引用即列入 | 永不列入 |
"""
UPLOAD_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="檔案不合法",
        examples={
            "格式不支援": "檔案內容不是支援的格式（圖片：JPG/PNG/GIF/WebP；影片：MP4/WebM）",
            "型別不一致": "檔案內容與宣告的格式不一致",
            "超過大小": "檔案大小超過限制（最大 200 MB）",
            "缺少檔名": "無效的檔案，缺少檔案名稱",
        },
    )
    | doc_from_exc(FileStorageError, description="檔案儲存服務暫時無法使用"),
)

# =========================================
#  Update Purpose API (調整檔案用途)
# =========================================
UPDATE_PURPOSE_SUMMARY = "[Admin] 調整檔案用途"
UPDATE_PURPOSE_DESC = """
## 功能說明
把既有檔案在「素材庫永久資產」與「一般附件」之間切換，不需重新上傳。

| `purpose` | 效果 |
|---|---|
| `library` | 收編為素材庫資產，之後不再被孤兒清除 |
| `attachment` | 退回一般附件；若未被任何內容引用即成為孤兒（見下方 grace period 說明） |

grace period 以檔案建立時間（`created_at`）計算，不是退回的時間：建立已超過 24 小時的檔案退回 `attachment` 後，
下一次清除孤兒時就會被刪除。

## 使用情境
- 早期上傳、想長期保留但沒綁定任何內容的檔案，改為 `library` 避免被批次清掉
- 誤設為素材庫的檔案改回 `attachment`，交還給既有的孤兒回收流程
"""
UPDATE_PURPOSE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到檔案", examples={"找不到": "找不到該檔案"}),
)
