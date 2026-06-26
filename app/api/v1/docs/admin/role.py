from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import BusinessError, ConflictError, NotFoundError

# =========================================
# 角色權限管理 (Role Management)
# =========================================
ROLE_LIST_SUMMARY = "[Admin] 取得角色列表"
ROLE_LIST_DESC = """
## 功能說明
取得系統內所有定義的角色 (User Roles) 及其對應的權限列表。
"""
ROLE_LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES)

ROLE_CREATE_SUMMARY = "[Admin] 建立新角色"
ROLE_CREATE_DESC = """
## 功能說明
定義一個新的使用者角色，並賦予特定的權限。

## 限制
- **name**: 角色代碼必須唯一 (e.g., `editor`)。
- **permissions**: 必須是系統認可的權限字串列表。
"""
ROLE_CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(ConflictError, description="角色已存在", examples={"代碼重複": "角色代碼 editor 已存在"}),
)

ROLE_UPDATE_SUMMARY = "[Admin] 修改角色與權限"
ROLE_UPDATE_DESC = """
## 功能說明
更新角色的顯示名稱或權限列表。

## 注意事項
- 修改權限時為**全量覆蓋** (Full Replace)。
- 系統會保護 `admin` 角色，防止移除關鍵管理權限。
"""
ROLE_UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="角色不存在", examples={"找不到": "角色不存在"})
    | doc_from_exc(BusinessError, description="操作違反系統規則", examples={"保護機制": "無法移除超級管理員的權限"}),
)

ROLE_DELETE_SUMMARY = "[Admin] 刪除角色"
ROLE_DELETE_DESC = """
## 功能說明
刪除指定角色。

## ⚠️ 限制與保護
以下情況**無法刪除**：
1. 系統預設管理員 (`admin`)。
2. 目前被設定為「新註冊預設」的角色 (`is_default=True`)。
3. (選用) 尚有使用者隸屬於該角色時。
"""
ROLE_DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | doc_from_exc(NotFoundError, description="角色不存在", examples={"找不到": "角色不存在"})
    | doc_from_exc(
        BusinessError,
        description="拒絕刪除",
        examples={"系統保護": "無法刪除系統預設管理員角色", "預設角色": "無法刪除系統預設會員角色"},
    ),
)
