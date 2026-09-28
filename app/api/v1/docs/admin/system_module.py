from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import NotFoundError, RedisUnavailableError
from app.shared.constants import MODULE_ACCESS_BULK_GRANT_MAX_USERS

# =========================================
# 系統模組管理 (System Modules)
# =========================================
MODULES_SUMMARY = "[Admin] 取得所有系統模組列表"
MODULES_DESC = """
## 功能說明
列出系統中所有的功能模組 (包含啟用與停用狀態的模組)。
此清單用於後台管理，讓管理員總覽目前系統支援的功能。

模組代碼由後端 `ModuleCode` 與啟動 bootstrap 維護，**不提供** Admin 建立或刪除模組的 API；
要暫停模組請改用 PATCH `is_active=false`。
"""
MODULES_RESPONSES = BASE_RESPONSES

MODULE_UPDATE_SUMMARY = "[Admin] 修改系統模組"
MODULE_UPDATE_DESC = """
## 功能說明
更新特定系統模組的顯示資訊或全域啟用狀態。

## 全域停用（`is_active=false`）
- 維護開關：已授權的一般使用者呼叫該模組 API 會立即收到 503 `MODULE_UNAVAILABLE`，Admin 不受限制。
- 同時從模組目錄隱藏並停止接受新申請。
- **不改動任何使用者授權**；重新設為 `true` 後，原本已授權的使用者立刻恢復使用。
- 停用狀態同步到 Redis 失敗時回 503；DB 與快取可能尚未一致，請以相同內容重試。
"""
MODULE_UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到模組": "找不到該模組"})
    | doc_from_exc(RedisUnavailableError, description="停用狀態同步失敗，請以相同內容重試"),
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

GRANT_BULK_SUMMARY = "[Admin] 批量開通模組給多個指定使用者"
GRANT_BULK_DESC = f"""
## 功能說明
管理員一次性為多個指定使用者開通特定模組，不需要使用者各自申請。

`user_ids` 為必填，1 至 {MODULE_ACCESS_BULK_GRANT_MAX_USERS} 筆；若要開通給大量使用者，請自行分批呼叫。
這是**一次性補發**給現有使用者的動作，不會影響之後新註冊使用者的預設模組（預設模組由後端
`DEFAULT_ACTIVE_MODULES` 設定決定）。

處理過程中若某個使用者的 id 已不存在會靜默略過；若某個使用者處理失敗（例如處理當下被刪除），
不會讓整批操作失敗，會計入回應的 `failed_count`，其餘使用者照常處理。
"""
GRANT_BULK_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到模組": "模組不存在"}),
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

ACCESS_LOGS_SUMMARY = "[Admin] 搜尋使用者模組授權狀態"
ACCESS_LOGS_DESC = """
## 功能說明
列出每位使用者對各模組**目前**的授權狀態（PENDING／ACTIVE／REJECTED／REVOKED），支援多維度過濾與分頁，
供管理員審核申請與管理權限。

## 注意
- 每位使用者對每個模組只有一筆資料；grant／revoke 會原地覆寫狀態，**不保留歷史變更**。
- 不記錄操作者，**不可作為稽核紀錄**使用。
"""
ACCESS_LOGS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
