from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import ConflictError, NotFoundError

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
ACCESS_LOGS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
