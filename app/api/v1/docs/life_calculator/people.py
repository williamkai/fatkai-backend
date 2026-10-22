from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import BusinessError, NotFoundError
from app.features.life_calculator.constants import LIFE_CALCULATOR_PEOPLE_MAX_PER_USER

# =========================================
#  List People API
# =========================================
LIST_PEOPLE_SUMMARY = "列出追蹤對象"
LIST_PEOPLE_DESC = (
    "列出目前使用者的人生計算器追蹤對象（自己與家人）。不分頁：每位使用者最多 "
    f"{LIFE_CALCULATOR_PEOPLE_MAX_PER_USER} 位追蹤對象（建立時檢查，超過回 400），回應為有界清單。"
)


# =========================================
#  Sync People API
# =========================================
SYNC_PEOPLE_SUMMARY = "[PWA] 追蹤對象增量同步"
SYNC_PEOPLE_DESC = "依 updated_at 游標分頁查詢異動紀錄（含已刪除），供裝置本地鏡像追上伺服器狀態。"


# =========================================
#  Create Person API
# =========================================
CREATE_PERSON_SUMMARY = "新增追蹤對象"
CREATE_PERSON_DESC = (
    "新增一個人生計算器追蹤對象（自己或家人）。生日不可晚於台北曆日今日；"
    f"每位使用者最多 {LIFE_CALCULATOR_PEOPLE_MAX_PER_USER} 位追蹤對象，超過回 400。"
)


# =========================================
#  Update Person API
# =========================================
UPDATE_PERSON_SUMMARY = "修改追蹤對象"
UPDATE_PERSON_DESC = "修改指定追蹤對象的關係/稱謂、生日（不可晚於今日）、性別或預計壽命。"


# =========================================
#  Delete Person API
# =========================================
DELETE_PERSON_SUMMARY = "刪除追蹤對象"
DELETE_PERSON_DESC = "軟刪除指定追蹤對象；綁定此對象的目標會保留但解除綁定。"

# 全路由需登入（CurrentUser）；Life Calculator 沒有 Module guard，因此沒有 403。
# 外人的 ID 與不存在的 ID 一律回 404，不洩漏資源是否存在（L-058）。
AUTH_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], AUTH_ERROR_401)
SYNC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | VALIDATION_ERROR_422
)
CREATE_PERSON_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError, description="違反業務規則", examples={"超過上限": "追蹤對象最多 N 位，請先刪除不需要的對象"}
    ),
)
ITEM_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在或不屬於本人", examples={"找不到": "找不到該追蹤對象"}),
)
