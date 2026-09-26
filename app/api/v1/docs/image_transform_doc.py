# app/api/v1/docs/image_transform_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    NOT_FOUND_ERROR_404,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import BusinessError, RateLimitError

# =========================================
#  Options (可選風格與參數範圍)
# =========================================
OPTIONS_SUMMARY = "取得圖片轉換的可選風格與參數範圍"
OPTIONS_DESC = """
## 功能說明
回傳啟用中的風格（依排序）與一般使用者可調整參數的範圍。
風格由管理員在後台建立；`defaults` 是該風格的預設值，建立 Job 時省略的參數會沿用。

## 可調整參數
- `strength`：轉換強度，越高越不像原圖。
- `steps`：取樣步數，越高越細緻也越慢（實際執行約 `steps × strength` 步）。
- `guidance_scale`：越高越貼近風格提示詞。
- `seed`：固定後同一張圖會得到同樣的結果；`defaults.seed` 為 null 代表每次隨機。
"""
OPTIONS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | PERMISSION_ERROR_403,
)

# =========================================
#  Create (上傳圖片並建立轉換 Job)
# =========================================
CREATE_SUMMARY = "上傳圖片並建立轉換 Job"
CREATE_DESC = """
## 功能說明
以 `multipart/form-data` 上傳原圖並指定 `style_id`，建立一筆 `pending` 的圖片轉換 Job。
可另外指定 `strength`、`steps`、`guidance_scale`、`seed` 覆寫風格預設值；省略則沿用預設，
`seed` 在風格預設也未指定時隨機決定。實際使用的參數會存在 Job 上（回應的 `params`）。
原圖與 Job 寫入成功後才排入背景 worker 佇列；worker 以 CPU 逐筆處理，完成時間不固定。

## 💡 取得結果
第一版不主動推播：前端以 `GET /image-transforms/{job_id}` 輪詢，直到 `status` 變成
`succeeded`（`result_url` 有值）或 `failed`（`error_message` 說明原因）。
逾時分兩段：排隊超過 24 小時仍未開始處理，或 worker 開始處理後超過 1 小時仍未完成，都會被標記為 `failed`。
排隊中與處理中的狀態都是 `pending`。

## 參數限制
- `style_id`：`GET /image-transforms/options` 回傳的啟用中風格；不存在或已停用回 404。
- 可調整參數的範圍見 `GET /image-transforms/options` 的 `limits`，超出範圍回 422。
- 原圖格式與大小限制同 `/files/upload`（JPG／PNG／GIF／WebP，最大 10 MB）。
- 每位使用者同時最多 3 筆 `pending` 的 Job。

## 模組權限
- 須持有 **IMAGE_TOON** 模組（管理員免檢）。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | PERMISSION_ERROR_403
    | NOT_FOUND_ERROR_404
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="圖片格式不符或同時處理中的 Job 已達上限",
        examples={
            "格式不符": "檔案內容不是有效的圖片格式",
            "超過上限": "同時處理中的圖片最多 3 張，請等待完成後再上傳",
        },
    )
    | doc_from_exc(RateLimitError, description="建立次數超過限制"),
)

# =========================================
#  List (我的轉換 Job 列表)
# =========================================
LIST_SUMMARY = "我的圖片轉換 Job 列表"
LIST_DESC = """
## 功能說明
分頁列出目前使用者自己的圖片轉換 Job，依建立時間新到舊排序。
管理員的試跑 Job（`is_trial: true`，`style` 為 null）也會出現在自己的列表中。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | PERMISSION_ERROR_403 | VALIDATION_ERROR_422,
)

# =========================================
#  Detail (查詢單筆 Job)
# =========================================
DETAIL_SUMMARY = "查詢圖片轉換 Job"
DETAIL_DESC = """
## 功能說明
查詢目前使用者自己的單筆圖片轉換 Job，供前端輪詢轉換狀態。
不屬於目前使用者的 Job 一律回傳 404，不透露是否存在。
"""
DETAIL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | PERMISSION_ERROR_403 | NOT_FOUND_ERROR_404 | VALIDATION_ERROR_422,
)
