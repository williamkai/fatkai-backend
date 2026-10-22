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
取得資料庫中所有角色。v1 只允許建立與指派內建的 `admin`、`user`；尚未清除的歷史自訂角色也會出現在清單中，
方便管理員移轉使用者後刪除，但**不可再指派**給使用者。細粒度功能存取由 Module 審核管理，非 Role permissions。
"""
ROLE_LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES)

ROLE_CREATE_SUMMARY = "[Admin] 建立新角色"
ROLE_CREATE_DESC = """
## 功能說明
建立系統角色（v1 僅允許內建代碼）。

## 限制
- **name**：僅允許 `admin` 或 `user`（bootstrap 通常已存在，多為衝突 409）。
- **permissions**：DB 欄位保留，v1 runtime 未用於 API 授權；一般使用者靠 Module，`admin` 繞過 Module guard。
- 不可建立自訂代碼（如 `editor`）→ 422。
"""
ROLE_CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(ConflictError, description="角色已存在", examples={"代碼重複": "角色代碼 user 已存在"}),
)

ROLE_UPDATE_SUMMARY = "[Admin] 修改角色與權限"
ROLE_UPDATE_DESC = """
## 功能說明
更新角色的顯示名稱或權限列表。

## 注意事項
- 修改權限時為**全量覆蓋** (Full Replace)。
- 系統會保護 `admin` 角色，防止移除關鍵管理權限。
- **is_default**：全庫最多一筆 `true`，且僅 `user` 角色可設為 `true`（`admin` 與其他自訂角色皆會拒絕）；設為 `true`
時會清除其他角色的 default。
- **is_default 不可被顯式清空**：`is_default: false` 一律拒絕，切換 default 只能透過將另一個 `user` 角色設為 `true`
完成（會自動清除舊的 default）。
- explicit `null` 欄位（如 `is_default: null`）→ 422。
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

## 限制與保護
v1 系統內建角色（`admin`、`user`）**不可刪除**。歷史自訂角色若仍存在於 DB 且無使用者綁定時可刪除；
若仍有使用者綁定，資料庫會拒絕刪除並回傳 409，須先將使用者移轉至其他角色。
"""
ROLE_DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="角色不存在", examples={"找不到": "角色不存在"})
    | doc_from_exc(
        BusinessError,
        description="拒絕刪除",
        examples={"系統保護": "無法刪除系統內建角色"},
    )
    | doc_from_exc(
        ConflictError,
        description="仍有使用者綁定此角色",
        examples={"綁定衝突": "此角色仍有使用者綁定，請先移轉使用者後再刪除"},
    ),
)
