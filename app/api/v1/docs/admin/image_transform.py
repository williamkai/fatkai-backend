from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import NOT_FOUND_ERROR_404, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import BusinessError, ConflictError

_MODEL_CHECK_NOTE = """
## 模型檔檢查
`params` 引用的主模型與每個 LoRA 都必須出現在 worker 回報的模型清單中（`GET /admin/image-transform/models`），
且類型正確（主模型為 checkpoint、LoRA 為 lora）並為 SD 1.5。worker 未上線時無法確認，回 409。
模型檔需自行放到伺服器的 models 目錄，worker 約每 60 秒重新掃描一次。
"""

_PARAMS_ERRORS: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="引用的模型檔不存在或不相容",
        examples={"找不到模型": "伺服器上找不到主模型：example.safetensors"},
    ),
)

# =========================================
# 風格管理 (Styles)
# =========================================
STYLES_SUMMARY = "[Admin] 取得所有圖片轉換風格"
STYLES_DESC = """
## 功能說明
列出所有未刪除的風格（含停用），依 `sort_order`、`id` 排序，包含完整的生成參數。
"""
STYLES_RESPONSES = BASE_RESPONSES

STYLE_CREATE_SUMMARY = "[Admin] 建立圖片轉換風格"
STYLE_CREATE_DESC = f"""
## 功能說明
建立一個風格，啟用後一般使用者即可在 `GET /image-transforms/options` 看到並選用。
`code` 建立後不可修改，未刪除的風格中不可重複。
{_MODEL_CHECK_NOTE}"""
STYLE_CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | _PARAMS_ERRORS
    | doc_from_exc(
        ConflictError,
        description="風格代碼重複或 worker 未上線",
        examples={"代碼重複": "風格代碼 cartoon 已存在"},
    ),
)

STYLE_UPDATE_SUMMARY = "[Admin] 修改圖片轉換風格"
STYLE_UPDATE_DESC = f"""
## 功能說明
部分更新風格；`params` 需整包傳入，會完整取代原本的生成參數。
修改只影響之後建立的 Job，既有 Job 保留建立時的參數快照。
{_MODEL_CHECK_NOTE}"""
STYLE_UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | NOT_FOUND_ERROR_404
    | _PARAMS_ERRORS
    | doc_from_exc(ConflictError, description="worker 未上線，無法確認模型檔"),
)

STYLE_DELETE_SUMMARY = "[Admin] 刪除圖片轉換風格"
STYLE_DELETE_DESC = """
## 功能說明
軟刪除風格：一般使用者不再看到，既有 Job 仍保留風格名稱與參數快照。刪除後可重新使用同一個 `code`。
"""
STYLE_DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | NOT_FOUND_ERROR_404 | VALIDATION_ERROR_422,
)

# =========================================
# 模型清單 (Models)
# =========================================
MODELS_SUMMARY = "[Admin] 取得 worker 上的模型清單"
MODELS_DESC = """
## 功能說明
回傳 worker 最後一次回報的模型清單（主模型與 LoRA），供建立風格與試跑時選擇。
worker 約每 60 秒回報一次，超過 3 分鐘未回報即視為未上線，回傳 `worker_online: false` 與空清單。

- `base`：只有 `sd15` 可以使用。
- `suggested_tags`：LoRA 訓練標籤中最常出現者，通常包含 trigger word，可加入提示詞。
"""
MODELS_RESPONSES = BASE_RESPONSES

# =========================================
# 試跑 (Trials)
# =========================================
TRIAL_CREATE_SUMMARY = "[Admin] 以自訂參數試跑圖片轉換"
TRIAL_CREATE_DESC = f"""
## 功能說明
以 `multipart/form-data` 上傳原圖，並以 `params` 欄位傳入 GenerationParams 的 JSON 字串，
建立一筆屬於管理員自己的試跑 Job（`is_trial: true`、`style: null`）。`seed` 為 null 時隨機。
之後以一般的 `GET /image-transforms/{{job_id}}` 輪詢結果；每人同時最多 3 筆 `pending` 的限制同樣適用。
{_MODEL_CHECK_NOTE}"""
TRIAL_CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="模型檔不存在或不相容、圖片格式不符，或同時處理中的 Job 已達上限",
        examples={
            "找不到模型": "伺服器上找不到主模型：example.safetensors",
            "超過上限": "同時處理中的圖片最多 3 張，請等待完成後再上傳",
        },
    )
    | doc_from_exc(ConflictError, description="worker 未上線，無法確認模型檔"),
)
