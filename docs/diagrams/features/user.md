# user 功能流程
來源檔案：
- `CONTEXT.md`（Module／permission epoch 相關段落，以 grep 讀取）
- `AGENTS.md`
- `docs/adr/0001-module-access-in-jwt-with-redis-reauth.md`
- `docs/adr/0010-global-module-kill-switch-in-redis.md`
- `app/api/v1/endpoints/user.py`
- `app/api/v1/endpoints/admin/__init__.py`
- `app/api/v1/endpoints/admin/user.py`
- `app/api/v1/endpoints/admin/role.py`
- `app/api/v1/endpoints/admin/system_module.py`
- `app/features/user/models/user.py`
- `app/features/user/models/user_profile.py`
- `app/features/user/models/user_module_access.py`
- `app/features/user/models/system_module.py`
- `app/features/user/models/user_role.py`
- `app/features/user/models/user_social_account.py`
- `app/features/user/repositories/user_repo.py`
- `app/features/user/repositories/user_module_access_repo.py`
- `app/features/user/repositories/system_module_repo.py`
- `app/features/user/repositories/user_role_repo.py`
- `app/features/user/services/user_service.py`
- `app/features/user/services/admin_service.py`
- `app/features/user/services/module_availability_service.py`
- `app/features/user/use_cases/update_system_module_use_case.py`
- `app/features/user/schemas/user_schema.py`（class 與 validator）
- `app/features/user/schemas/admin_schema.py`（class 與 validator）
- `app/features/user/schemas/user_preferences_schema.py`（class 摘要）
- `app/use_cases/admin/admin_permission_change_use_case.py`
- `app/features/auth/services/permission_epoch_service.py`
- `app/features/auth/services/auth_service.py`（`get_current_user`、`_assert_not_revoked`、`refresh_token`、`build_token_for_user`）
- `app/features/auth/services/token_service.py`（`create_access_token` 簽名）
- `app/api/dependencies/guards/auth.py`
- `app/api/dependencies/guards/permissions.py`
- `app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`（以 grep 確認組裝）
- `app/core/bootstrap.py`（`sync_module_availability`）
- `app/core/setup/lifespan.py`（以 grep 確認呼叫點）
- `app/shared/constants.py`（`ModuleAccessStatus`、`ModuleCode`、常數）
- `app/shared/base_repository.py`（`_save_to_db` 僅 flush）

## 概觀
`user` feature 是 Shared Kernel，擁有 `User`、`UserProfile`、`UserRole`、`UserModuleAccess`、`SystemModule`、`UserSocialAccount` 六張表。註冊與登入屬 auth，見 `docs/diagrams/features/auth.md`（`POST /v1/users/register` 入口在 `user.py` 但邏輯在 auth，本文不重畫）。
使用者自助：個人資料讀寫（`/v1/users/me`）、模組申請（`/v1/users/modules`）。管理員：使用者停權／改角色、模組授權／撤銷／批次授權、角色 CRUD、系統模組維護開關（皆掛在 `/v1/admin/*`，router 層 `Depends(get_current_superuser)`）。
Redis 用途：`permission_epoch:{user_id}`（權限版本快取，見流程 4）與 `system_modules:disabled`（全域停用 Module code 的 Set，見流程 5）。
權限變更一律走 Use Case（`AdminPermissionChangeUseCase`、`UpdateSystemModuleUseCase`）：Service 只 flush，Use Case 負責 Redis 預發布、單次 commit、commit 後修復。
本 feature 沒有帳號軟刪除（見「待確認」）。

## 1. 個人資料讀取與更新
`GET /v1/users/me`、`PATCH /v1/users/me`；皆注入 `CurrentUser`，由 `UserService` 處理，`user_id` 取自 token。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant SV as UserService
    participant RP as UserRepository
    participant DB as PostgreSQL

    FE->>EP: PATCH me
    EP->>EP: UserProfileUpdate 驗證
    EP->>SV: update_me(user_id, obj_in)
    SV->>SV: model_dump exclude_unset 並拆出 preferences
    alt profile 欄位與 preferences 皆空
        SV->>RP: get_full_by_id
        RP->>DB: SELECT user role profile module_access
        SV-->>FE: UserRead 不 commit
    else 有變更
        SV->>RP: lock_or_create_profile
        RP->>DB: SELECT profile FOR UPDATE
        opt profile 不存在
            RP->>DB: INSERT ON CONFLICT DO NOTHING
            RP->>DB: SELECT profile FOR UPDATE
        end
        opt 有 preferences patch
            SV->>SV: _merge_preferences 合併
            SV->>SV: UserPreferences.model_validate
        end
        SV->>RP: update_profile
        RP->>DB: flush 後 get_full_by_id
        SV->>DB: commit
        SV-->>FE: UserRead
    end
```

- commit：`UserService.update_me` 在最後 commit 一次；無變更的早退路徑不 commit。`UserRepository` 只 flush。
- 鎖與冪等：`lock_or_create_profile` 以 `FOR UPDATE` 序列化同一使用者的 read-modify-write，缺 Profile 時以 `ON CONFLICT DO NOTHING` 建立（程式註解標示 M-004、M-005）。
- preferences 合併：`_merge_preferences` 對 `diet_log`／`note` 做子欄位合併，`search_keywords`、`tag_shortcuts` 為整包替換；合併後以 `UserPreferences` 再驗證並 `model_dump(mode="json")` 存入 `preferences`（JSONB）。
- 輸入驗證（`UserProfileUpdate`）：三個營養素比例需同時提供且總和為 100；`birthday` 不可晚於 `today_tpe()`；`carbs_ratio`、`protein_ratio`、`fat_ratio`、`goal_type`、`calorie_offset`、`preferences` 不可顯式 null。
- 權限守衛：僅 `CurrentUser`（Cookie access token）；不需 `require_module`。此路徑不 bump permission epoch。
- Redis：`CurrentUser` 解析時的 epoch 與 JTI 檢查（見流程 4），本流程本身不寫 Redis。
- 錯誤處理：使用者不存在拋 `NotFoundError`（`get_full_by_id`）。

## 2. 模組申請與可用模組列表
`GET /v1/users/modules`、`POST /v1/users/modules/{module_code}/apply`。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant SV as UserService
    participant SR as SystemModuleRepository
    participant AR as UserModuleAccessRepository
    participant DB as PostgreSQL

    FE->>EP: POST apply
    EP->>SV: apply_module(user_id, module_code)
    SV->>SR: get_by_code
    alt 模組不存在或 is_active 為 false
        SV-->>FE: NotFoundError
    end
    SV->>AR: get_record(user_id, module_id)
    alt 已有紀錄
        alt ACTIVE 或 PENDING
            SV-->>FE: ModuleApplyResult 冪等回覆
        else REJECTED 或 REVOKED
            SV->>AR: reapply_if_status_unchanged
            AR->>DB: UPDATE 條件式改為 PENDING
            alt rowcount 為 1
                SV->>DB: commit
                SV-->>FE: PENDING 已重新送出
            else 狀態已被他人改動
                SV->>AR: refresh
                SV-->>FE: 依最新狀態回覆
            end
        end
    else 無紀錄
        SV->>AR: create status PENDING
        alt INSERT 撞 unique
            SV->>DB: rollback
            SV->>AR: get_record winner
            SV-->>FE: 依 winner 狀態回覆
        else 成功
            SV->>DB: commit
            SV-->>FE: PENDING 申請已送出
        end
    end
```

- `GET /v1/users/modules`：`get_available_modules` 以 `get_with_module_access_by_id` 與 `SystemModuleRepository.get_all_active` 組合，未申請者 `current_status` 為 `"none"`；只列 `is_active` 為 true 的模組，不 commit。
- commit：`apply_module` 各成功路徑自行 commit 一次；早退（冪等回覆）不 commit。
- 冪等與鎖：`(user_id, module_id)` 有 `uq_user_module_access` 唯一約束；重新申請用條件式 UPDATE（`status == expected_status`）；INSERT 競態時 `_resolve_apply_insert_conflict` rollback 後回 winner 現況，winner 也不存在則拋 `DatabaseError`。
- 權限守衛：僅 `CurrentUser`。使用者申請本身不 bump epoch（狀態為 PENDING，不進 token 的 `active_modules`）。
- 申請通過的唯一路徑是管理員 grant（流程 3.2）。

## 3. 管理員變更使用者權限
掛載於 `/v1/admin`，router 層 `get_current_superuser`（`is_admin` 為 false 時拋 `AccessDeniedError`）。

### 3.1 停權或變更角色
`PATCH /v1/admin/users/{user_id}/status`，Use Case：`AdminPermissionChangeUseCase.update_user_status`。

```mermaid
sequenceDiagram
    participant AD as Admin
    participant EP as Endpoint
    participant UC as AdminPermissionChangeUseCase
    participant AS as AdminService
    participant RP as UserRepository
    participant PE as PermissionEpochService
    participant RD as Redis
    participant DB as PostgreSQL

    AD->>EP: PATCH status
    EP->>UC: update_user_status(user_id, obj_in)
    UC->>AS: _update_user_status_uncommitted
    AS->>RP: get_full_by_id
    AS->>RP: role_repo.get_by_id 驗證 role
    alt 指派 admin 給非 admin 或停權降權唯一 admin
        AS-->>AD: BusinessError
    end
    AS->>AS: 比對 is_active 與 role 是否真的改變
    AS->>RP: update
    opt is_active 或 role 有變
        AS->>RP: increment_permission_epoch
        RP->>DB: UPDATE permission_epoch + 1 RETURNING
    end
    AS-->>UC: result 與 new_epoch
    alt new_epoch 為 None
        UC->>DB: commit
    else 有新 epoch
        UC->>PE: prepublish_epoch TTL 60 秒
        PE->>RD: EVAL Lua 單調 SET
        UC->>DB: commit
        UC->>PE: repair_epoch 無 TTL
        PE->>RD: EVAL Lua 單調 SET 或 PERSIST
    end
    UC-->>AD: UserReadAdmin
```

- commit：`AdminPermissionChangeUseCase._commit_with_epoch` 一次 commit；`AdminService._update_user_status_uncommitted` 只 flush。
- 只有 `is_active` 或角色值「真的改變」才 bump epoch；PATCH body 帶相同值為 no-op（`new_epoch` 為 None，直接 commit，不動 Redis）。
- 業務規則：只能指派 `RoleName.ADMIN`／`RoleName.USER`（`_get_valid_role`）；不可把 admin 指派給其他使用者；不可停權或降權唯一的管理員。
- Redis 順序（fail-closed）：commit 前 `prepublish_epoch` 失敗（重試 3 次、間隔 0.05 秒後）拋 `EpochSyncError`，此時尚未 commit，DB 會由 `get_db()` rollback；commit 後 `repair_epoch` 失敗同樣拋 `EpochSyncError`（此時 DB 已 commit，請求對管理員顯示失敗，需重試）。
- Lua 單調規則：incoming 大於 current 才寫；`incoming == current` 且 ttl 為 0 時只 `PERSIST`，避免舊任務覆寫。
- 輸入驗證：`UserUpdateAdmin` 的 `is_active`、`role_id` 不可顯式 null。

### 3.2 單一模組授權與撤銷
`POST /v1/admin/modules/users/{user_id}/modules/grant`、`POST /v1/admin/modules/users/{user_id}/modules/revoke`。

```mermaid
sequenceDiagram
    participant AD as Admin
    participant EP as Endpoint
    participant UC as AdminPermissionChangeUseCase
    participant AS as AdminService
    participant AR as UserModuleAccessRepository
    participant PE as PermissionEpochService
    participant DB as PostgreSQL

    AD->>EP: POST grant 或 revoke
    EP->>UC: grant_module_access 或 revoke_module_access
    UC->>AS: _grant_module_access_uncommitted
    AS->>AS: 查 SystemModule 與 User 存在
    AS->>AR: get_record
    alt grant 且已 ACTIVE
        AS-->>UC: record 與 None
    else 需要轉態
        alt 已有 row
            AS->>AR: set_status_if_changed 為 ACTIVE
        else 無 row
            AS->>AR: _insert_active_access SAVEPOINT
            Note over AS,AR: 撞 unique 則對 winner 條件式升 ACTIVE
        end
        AS->>DB: increment_permission_epoch 僅當 changed 為 True
        AS-->>UC: record 與 new_epoch
    end
    UC->>UC: _commit_with_epoch
    Note over UC,PE: prepublish 後 commit 後 repair 同 3.1
    UC-->>AD: UserModuleAccessRead
```

- revoke 路徑（`_revoke_module_access_uncommitted`）：找不到 row 拋 `NotFoundError`；已是 `REVOKED` 為 no-op（`new_epoch` 為 None）；否則 `set_status_if_changed(..., REVOKED, admin_note="管理員手動撤銷")`，changed 才 bump epoch。
- grant 可把 `PENDING`、`REJECTED`、`REVOKED` 直接轉為 `ACTIVE`，也可對無申請紀錄者直接建立 ACTIVE。
- 鎖與冪等：`set_status_if_changed` 以 `WHERE status != 目標` 的條件式 UPDATE，並行時只有一個請求 `rowcount == 1`（程式註解 L-005），另一請求不會重複 bump epoch。
- 錯誤：模組或使用者不存在 `NotFoundError`；寫入後讀不到紀錄拋 `DatabaseError`。

### 3.3 批次模組授權
`POST /v1/admin/modules/grant-bulk`，Use Case：`AdminPermissionChangeUseCase.grant_module_access_bulk`。

```mermaid
sequenceDiagram
    participant AD as Admin
    participant UC as AdminPermissionChangeUseCase
    participant AS as AdminService
    participant PE as PermissionEpochService
    participant DB as PostgreSQL

    AD->>UC: grant_module_access_bulk(obj_in)
    UC->>AS: get_target_user_ids_for_bulk_grant
    Note over UC,AS: 不存在的 id 靜默略過
    loop 每位目標使用者
        UC->>AS: _grant_module_access_uncommitted
        alt 拋 AppExceptionError
            UC->>UC: failed_count 加 1 並記 warning
        else 成功
            UC->>UC: new_epoch 為 None 計 already_active 否則計 granted 並暫存 epoch
        end
    end
    loop pending_epochs
        UC->>PE: prepublish_epoch
    end
    UC->>DB: commit 一次
    loop pending_epochs
        UC->>PE: repair_epoch
        Note over UC,PE: 失敗捕捉 EpochSyncError 只記 warning
    end
    UC-->>AD: ModuleAccessBulkGrantResult
```

- commit：整批只 commit 一次（`_commit_bulk_with_epochs`）。
- 與單筆不同：任一使用者的 `prepublish_epoch` 失敗會拋 `EpochSyncError`（此時尚未 commit）；commit 後單一使用者 `repair_epoch` 失敗只記 warning，該使用者的預發布 epoch 最多保留 60 秒，之後由 Cache-Aside 回填 DB 值（ADR-0001）。
- 單一使用者的 `AppExceptionError` 計入 `failed_count`；非預期例外直接往外拋。
- 回傳計數：`granted_count`、`already_active_count`、`failed_count`、`total_user_count`（後者為存在的使用者數）。

### 3.4 其他 admin 讀取與角色管理（無 epoch）
- `GET /v1/admin/users/`：`AdminService.get_users` 分頁（`per_page` 上限 100）。
- `GET /v1/admin/modules/users/{user_id}/modules`：`get_user_access_records`。
- `GET /v1/admin/modules/access-logs`：`search_access_records` 分頁，PENDING 排序優先。
- `GET／POST／PATCH／DELETE /v1/admin/roles/`：`AdminService.get_all_roles／create_role／update_role／delete_role`，每個寫入方法在 Service 內自行 commit 一次。
  - 建立與更新只允許 `admin`／`user`（schema 為 `RoleName` enum）；`is_default` 僅 `user` 角色可設，切換前 `clear_default_flags`，DB 有 partial unique index `uq_user_roles_one_default`，撞索引轉為 `ConflictError`。
  - `admin` 角色的 `permissions` 不可移除 `Permission.ALL`；`is_default` 不可設為 false；內建 `admin`／`user` 不可刪除；仍有使用者綁定時（FK RESTRICT）刪除轉為 `ConflictError`。

## 4. 權限失效如何在請求時生效（epoch 驗證）
被 `CurrentUser` 觸發，屬 auth 的 `AuthService.get_current_user`；與流程 3 的 Redis 寫入配對，故在此說明。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant GD as get_current_user
    participant AU as AuthService
    participant PE as PermissionEpochService
    participant RD as Redis
    participant DB as PostgreSQL

    FE->>GD: 請求帶 access_token Cookie
    GD->>AU: get_current_user(token)
    AU->>AU: decode_access_token 取 uid jti perm_epoch
    AU->>RD: EXISTS token_blacklist:jti
    alt 在黑名單
        AU-->>FE: TokenExpiredError
    end
    AU->>PE: get_current_for_validation(user_id)
    PE->>RD: GET permission_epoch:user_id
    alt cache miss
        PE->>DB: SELECT permission_epoch WHERE id
        PE->>RD: SET NX EX 7200
        opt NX 失敗
            PE->>RD: GET 取較大值
        end
    end
    alt token perm_epoch 小於 current
        AU-->>FE: TokenExpiredError 權限已變更
    else 通過
        AU-->>GD: TokenUser 含 role_name 與 active_modules
    end
```

- Redis 任何 `RedisError` 一律 fail-closed，轉 `RedisUnavailableError`（503）。
- 新 token 由換證取得：`AuthService.refresh_token` 從 DB `get_full_by_id` 重讀使用者，`build_token_for_user` 以 `user.active_modules`（僅 `status == ACTIVE` 的模組 code）與 `user.permission_epoch` 簽發；舊 access token 不會因換證而復活。帳號 `is_active` 為 false 時換證拋 `AuthenticationError`。
- 使用者的 `active_modules` 存在 JWT（`modules` claim），`require_module` 不查 DB。

## 5. 系統模組維護開關與 `require_module`
`PATCH /v1/admin/modules/{module_id}`（`UpdateSystemModuleUseCase.execute`）與受保護 endpoint 的 `require_module(...)` 守衛。

### 5.1 更新 SystemModule 並同步 Redis 停用集合

```mermaid
sequenceDiagram
    participant AD as Admin
    participant EP as Endpoint
    participant UC as UpdateSystemModuleUseCase
    participant AS as AdminService
    participant MA as ModuleAvailabilityService
    participant RD as Redis
    participant DB as PostgreSQL

    AD->>EP: PATCH modules module_id
    EP->>UC: execute(module_id, obj_in)
    UC->>AS: _update_module_uncommitted
    AS->>DB: 查詢並 UPDATE flush
    alt 模組不存在
        AS-->>AD: NotFoundError
    end
    AS-->>UC: SystemModuleRead
    alt result.is_active 為 false
        UC->>MA: set_disabled(code, disabled=True)
        MA->>RD: SADD system_modules:disabled
    end
    UC->>DB: commit
    alt result.is_active 為 true
        UC->>MA: set_disabled(code, disabled=False)
        MA->>RD: SREM system_modules:disabled
    end
    UC-->>AD: SystemModuleRead
```

- commit：`UpdateSystemModuleUseCase.execute` 一次 commit。
- 順序（fail-closed）：停用時先 SADD 再 commit；啟用時 commit 成功後才 SREM。Redis 失敗拋 `RedisUnavailableError`（503），管理員重送同一 PATCH 會再次同步（每次 PATCH 只要結果 `is_active` 為 true 就 SREM，為 false 就 SADD）。
- 若停用時 SADD 成功但 commit 失敗，Redis 集合已含該 code 而 DB 仍為啟用；程式沒有補償（見「待確認」）。
- 啟動時重建：`app/core/setup/lifespan.py` 呼叫 `sync_module_availability`，以 DB `is_active` 為 false 的 code 用 transaction pipeline（`DELETE` + `SADD`）取代整個集合。
- 此流程不 bump 任何使用者的 permission epoch。
- 輸入驗證：`SystemModuleUpdate` 的 `name`、`is_active` 不可顯式 null。

### 5.2 `require_module` 判斷順序

```mermaid
flowchart TD
    A[請求進入 require_module 的 _check] --> B[CurrentUser 解析 access token]
    B --> C{is_admin}
    C -- 是 --> OK[放行 回傳 current_user]
    C -- 否 --> D{每個 module_code 都在 active_modules}
    D -- 否 --> E[AccessDeniedError 403]
    D -- 是 --> F[ensure_available 讀 Redis SMEMBERS system_modules:disabled]
    F --> G{Redis 失敗}
    G -- 是 --> H[RedisUnavailableError 503]
    G -- 否 --> I{任一 code 在停用集合}
    I -- 是 --> J[ModuleUnavailableError 503]
    I -- 否 --> OK
```

- 授權檢查在前：沒有該模組的使用者一律 403，不透露維護狀態；admin 完全略過（包含全域停用）。
- `require_module(*codes)` 要求持有「全部」列出的模組；未傳入任何 code 會在建立時 `ValueError`。
- 每次受保護請求對一般使用者多一次 `SMEMBERS`；`DELETE /admin/modules/{id}` 已不存在（ADR-0010）。

## 6. 資料與狀態

### 6.1 UserModuleAccess 狀態機
狀態值：`ModuleAccessStatus` = `pending`／`active`／`rejected`／`revoked`。下圖只畫程式碼中實際找得到的轉換。

```mermaid
stateDiagram-v2
    [*] --> pending: 使用者 apply_module 首次申請
    [*] --> active: 管理員 grant 且無既有 row
    pending --> active: 管理員 grant
    rejected --> active: 管理員 grant
    revoked --> active: 管理員 grant
    active --> revoked: 管理員 revoke
    pending --> revoked: 管理員 revoke
    rejected --> revoked: 管理員 revoke
    rejected --> pending: 使用者再次 apply
    revoked --> pending: 使用者再次 apply
```

- `rejected` 在 `app/` 中沒有找到任何寫入該狀態的程式路徑（見「待確認」）；`pending`／`active` 為使用者再次 apply 時的冪等回覆，不轉態。
- 只有 `active` 進入 JWT 的 `modules` claim（`User.active_modules`）。

### 6.2 資料表關聯

```mermaid
erDiagram
    users ||--|| user_profiles : has
    users }o--|| user_roles : role_id
    users ||--o{ user_module_access : has
    users ||--o{ user_social_accounts : has
    system_modules ||--o{ user_module_access : module_id
```

- `users.role_id` FK 為 `RESTRICT`；`user_profiles`、`user_module_access`、`user_social_accounts` 的 `user_id` FK 為 `CASCADE`；`user_module_access.module_id` 為 `CASCADE`。
- `users.permission_epoch`（預設 0）於管理員變更 role／module／status 時遞增。
- 所有 relationship 為 `lazy="raise"`；`UserRepository._full_opts`、`_profile_only_opts`、`_module_access_opts` 決定載入圖。

## 觀察（非圖）
- `app/features/user/services/admin_service.py:123`（`update_role`）變更角色的 `permissions` 後未呼叫 `increment_permission_epoch`，也不經 Use Case；CONTEXT.md 與 ADR-0001 描述的 epoch 觸發條件是「User 的 Module、Role 或帳號狀態」變更（針對使用者本人的角色指派）。
- `app/features/user/services/admin_service.py:161`（`delete_role`）捕捉 `IntegrityError`，而同檔 `:117`、`:144` 捕捉 `DatabaseError` 並檢查 `__cause__`。
- `app/features/user/models/user_module_access.py:44` 定義 `expired_at`，`app/` 中除該模型外沒有其他程式引用；`app/features/user/models/user.py:84` 的 `active_modules` 只依 `status` 過濾。
- `app/features/user/services/user_service.py:113` 讀取 `ModuleAccessStatus.REJECTED`，`app/` 內沒有找到寫入該值的程式；管理員端只有 grant（設 ACTIVE）與 revoke（設 REVOKED）。
- `app/use_cases/admin/admin_permission_change_use_case.py:71-75`（批次）逐一 `prepublish_epoch` 期間若後面的使用者失敗拋 `EpochSyncError`，前面已預發布的 60 秒短效 epoch 仍留在 Redis（DB 尚未 commit，epoch 值大於 DB 值）；此為事實陳述，行為由 Lua 單調規則與 TTL 決定。
- `app/features/user/use_cases/update_system_module_use_case.py:25-29`：停用路徑 SADD 後若 `session.commit()` 失敗，沒有還原 Redis 的程式。
- `app/api/v1/endpoints/user.py:29`：router 為混合 Public 與需登入，`register` 為 Public（有標示註解）；其餘 endpoint 皆注入 `CurrentUser`，未發現與 AGENTS.md 明文規則衝突。

## 待確認
- 帳號軟刪除：`User` 模型未繼承 `SoftDeleteMixin`（`app/features/user/models/user.py:15` 為 `Base, TimestampMixin`），`app/features/user/` 與 `admin/user.py` 中沒有刪除使用者的 endpoint；「停用」僅有 `is_active` 切換（流程 3.1）。是否有其他刪除帳號流程（例如其他 feature 或營運腳本）未讀到。
- `ModuleAccessStatus.REJECTED` 的寫入來源：未找到；是否為預留或由未讀到的流程使用，待確認。
- `UserModuleAccess.expired_at` 的到期處理：`app/` 內未找到使用處，是否有排程或 worker 處理，待確認（未讀 `workers/`）。
- 停用 SystemModule 時 SADD 成功但 commit 失敗的補償方式：依 ADR-0010，管理員重送同一 PATCH 可重新同步，但程式碼中沒有自動補償，行為以文件說明為準。
- `app/api/v1/endpoints/admin/__init__.py` 掛載的 `exercise`、`food_item`、`file`、`email`、`note`、`image_transform` 屬其他 feature，本文未涵蓋。
- `Permission.ALL` 與 `UserRole.permissions` 在執行期是否被任何 guard 讀取：本次只看到 `update_role` 的保護檢查，`require_module`／`get_current_superuser` 皆以 `role_name`／`active_modules` 判斷，`permissions` 的實際消費點未確認。
- `UserSocialAccount` 的寫入流程屬 auth（`SocialLoginUseCase` 等），本文未重畫。
