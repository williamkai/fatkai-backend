from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import BusinessError, NotFoundError

# =========================================
# 使用者帳號管理 (User Management)
# =========================================
GET_USERS_SUMMARY = "[Admin] 取得使用者列表"
GET_USERS_DESC = """
## 功能說明
取得系統內所有註冊使用者的列表。支援分頁查詢。

## 參數說明
- **page**: 頁碼 (預設 1)。
- **per_page**: 每頁筆數 (預設 20, 最大 100)。
"""
GET_USERS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

UPDATE_STATUS_SUMMARY = "[Admin] 修改使用者狀態"
UPDATE_STATUS_DESC = """
## 功能說明
針對特定使用者進行狀態變更。

## 可修改欄位
- **is_active**: `true` (啟用) / `false` (停用/黑名單)。
- **role_id**: 在 `admin`／`user` 間變更角色。

## 限制
- 系統僅允許**唯一一名** admin：不可將 `role_id` 指派給其他一般使用者，把他們升級為 admin；
  也不可對現有 admin 停權或降權。兩者皆會直接回 400（`BusinessError`），不會有多名 admin
  互相保護「最後一名」的情境。
"""
UPDATE_STATUS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到使用者": "使用者不存在"})
    | doc_from_exc(
        BusinessError,
        description="業務規則拒絕",
        examples={
            "指派為 admin": "admin 為唯一最高權限者，不可指派給其他使用者",
            "停權或降權唯一管理員": "不可停權或降權唯一的管理員",
        },
    ),
)
