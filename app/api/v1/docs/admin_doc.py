from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import BusinessError, ConflictError, NotFoundError

# 💡 共用基底：Admin 所有 API 都需要超級管理員權限 (401 憑證失效, 403 非管理員)
BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)

# =========================================
# 使用者帳號管理 (User Management)
# =========================================
GET_USERS_SUMMARY = "[Admin] 取得使用者列表"
GET_USERS_DESC = """
## 功能說明
取得系統內所有註冊使用者的列表。支援分頁查詢。

## 參數說明
- **page**: 頁碼 (預設 1)。
- **size**: 每頁筆數 (預設 20, 最大 100)。
"""
# 包含分頁參數，會有 422 驗證錯誤
GET_USERS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

UPDATE_STATUS_SUMMARY = "[Admin] 修改使用者狀態"
UPDATE_STATUS_DESC = """
## 功能說明
針對特定使用者進行狀態變更。

## 可修改欄位
- **is_active**: `true` (啟用) / `false` (停用/黑名單)。
- **role_id**: 變更使用者角色權限 (例如升級為管理員)。
"""
# 對應 AdminService.update_user_status
UPDATE_STATUS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到使用者": "使用者不存在"}),
)


# =========================================
# 系統模組管理 (System Modules)
# =========================================
MODULES_SUMMARY = "[Admin] 取得所有系統模組列表"
MODULES_DESC = """
## 功能說明
列出系統中所有的功能模組 (包含啟用與停用狀態的模組)。
此清單用於後台管理，讓管理員總覽目前系統支援的功能。
"""
MODULES_RESPONSES = BASE_RESPONSES


MODULE_CREATE_SUMMARY = "[Admin] 建立系統模組"
MODULE_CREATE_DESC = """
## 功能說明
用於初始化或擴充系統功能時，註冊新的模組代碼。

## 限制
- `code` 必須是全域唯一的，不可重複建立。
"""
# 對應 AdminService.init_module
MODULE_CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(ConflictError, description="建立失敗 (資料衝突)", examples={"代碼重複": "模組代碼 XXX 已存在"}),
)


MODULE_UPDATE_SUMMARY = "[Admin] 修改系統模組"
MODULE_UPDATE_DESC = """
## 功能說明
更新特定系統模組的顯示資訊或全域啟用狀態。
"""
# 對應 AdminService.update_module
MODULE_UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到模組": "找不到該模組"}),
)


MODULE_DELETE_SUMMARY = "[Admin] 刪除系統模組"
MODULE_DELETE_DESC = """
## 功能說明
徹底刪除系統模組。

## ⚠️ 危險操作警告
刪除模組會觸發資料庫的 Cascade Delete，**連帶刪除所有使用者的授權紀錄**。請謹慎操作。
"""
# 對應 AdminService.delete_module
MODULE_DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到模組": "找不到該模組"}),
)


# =========================================
# 使用者授權管理 (User Access)
# =========================================
USER_ACCESS_SUMMARY = "[Admin] 查詢特定使用者的模組權限"
USER_ACCESS_DESC = """
## 功能說明
列出指定 `user_id` 的所有模組申請與授權紀錄。
"""
# 對應 AdminService.get_user_access_records
USER_ACCESS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到使用者": "使用者不存在"}),
)


GRANT_SUMMARY = "[Admin] 開通使用者模組權限"
GRANT_DESC = """
## 功能說明
管理員手動為使用者開通特定模組的存取權限。
"""
# 對應 AdminService.grant_module_access
GRANT_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError, description="資源不存在", examples={"找不到模組": "模組不存在", "找不到使用者": "使用者不存在"}
    ),
)


REVOKE_SUMMARY = "[Admin] 撤銷/停用使用者權限"
REVOKE_DESC = """
## 功能說明
管理員手動撤銷或封鎖使用者對特定模組的使用權。
"""
# 對應 AdminService.revoke_module_access
REVOKE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="資源不存在或無紀錄",
        examples={"找不到模組": "模組不存在", "無權限紀錄": "該使用者原本就沒有此模組權限"},
    ),
)


ACCESS_LOGS_SUMMARY = "[Admin] 搜尋模組授權紀錄 (綜合列表)"
ACCESS_LOGS_DESC = """
## 功能說明
後台專用的「全能查詢接口」，支援多維度過濾與分頁，方便管理員進行稽核與審查。
"""
# 包含分頁與過濾參數，會有 422 驗證錯誤
ACCESS_LOGS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

# =========================================
# 角色權限管理 (Role Management) 🔥 新增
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
