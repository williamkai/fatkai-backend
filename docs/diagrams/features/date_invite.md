# date_invite 功能流程
來源檔案：
- `CONTEXT.md`（Date Invite 段）、`AGENTS.md`
- `app/api/v1/endpoints/date_invite/__init__.py`、`app/api/v1/endpoints/date_invite/invites.py`、`app/api/v1/endpoints/date_invite/locations.py`、`app/api/v1/endpoints/date_invite/guest.py`
- `app/features/date_invite/models/date_invite.py`、`app/features/date_invite/models/date_invite_guest.py`、`app/features/date_invite/models/date_invite_location.py`、`app/features/date_invite/models/date_invite_response.py`、`app/features/date_invite/models/date_location.py`
- `app/features/date_invite/repositories/date_invite_repo.py`、`app/features/date_invite/repositories/date_invite_guest_repo.py`、`app/features/date_invite/repositories/date_invite_location_repo.py`、`app/features/date_invite/repositories/date_invite_response_repo.py`、`app/features/date_invite/repositories/date_location_repo.py`
- `app/features/date_invite/services/date_invite_service.py`、`app/features/date_invite/services/date_invite_guest_service.py`、`app/features/date_invite/services/date_location_service.py`
- `app/features/date_invite/use_cases/finalize_date_invite_use_case.py`
- `app/features/date_invite/schemas/invite_schema.py`、`app/features/date_invite/schemas/finalize_schema.py`、`app/features/date_invite/schemas/guest_public_schema.py`、`app/features/date_invite/schemas/_validators.py`、`app/features/date_invite/types.py`（`location_schema.py`、`guest_schema.py` 僅以 grep 讀欄位定義）
- `app/shared/constants.py`（`ModuleCode.DATE_INVITE`、`DateInviteStatus`、`DateInviteGuestStatus`、`DateInviteTimePeriod`、`DateInviteStyle`）
- `app/core/rate_limit.py`、`app/api/dependencies/guards/rate_limit.py`（`DateInviteGuestRateLimitDep`）、`app/api/dependencies/guards/permissions.py`（`require_module`）、`app/core/config.py`（`date_invite_guest_times`／`date_invite_guest_seconds`）
- `app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`
- `app/features/file/services/file_service.py`（`get_referenceable_file_for_update`）、`app/shared/base_repository.py`（`create`、`update_instance`、`soft_delete`）
- 未讀：`app/api/v1/docs/date_invite/*.py`（只用 grep 確認無 Turnstile 字樣）、`app/use_cases/file/admin_file_use_case.py`（僅 grep 看到引用 `DateLocationRepository`）

## 概觀
- date_invite 讓 Host（登入使用者）維護個人地點庫（`DateLocation`），建立邀請（`DateInvite`）並挑選候選地點（`DateInviteLocation`），為每位訪客產生獨立 token（`DateInviteGuest`），最後由 Host 定案。
- 訪客端完全公開、免登入，token 放在 `X-Guest-Token` header；只掛 `DateInviteGuestRateLimitDep`，不掛 `CurrentUser`、`require_module`。本流程未讀到 Turnstile。
- Host 端路由（`/v1/date-invites/locations`、`/v1/date-invites`）由 router 層級 `require_module(ModuleCode.DATE_INVITE)` 守衛，各 handler 再注入 `CurrentUser`。
- Redis 只用於訪客端 rate limit（sliding window）與 `require_module` 內的模組全域開關檢查；邀請、訪客、回覆資料全在 PostgreSQL。
- 並行控制靠 PostgreSQL 列鎖：Host 寫入、訪客提交、定案都先 `SELECT ... FOR UPDATE` 鎖父 `DateInvite`。
- 唯一使用 Use Case 的是定案（`FinalizeDateInviteUseCase`）；其餘 Service 各自在方法尾端 `commit()` 一次。

## 1. 建立邀請（含候選地點）
`POST /v1/date-invites/`：Host 帶入標題、可赴約區間、`expires_at`、風格與候選地點清單（至少 1 筆）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant IS as DateInviteService
    participant LR as DateLocationRepository
    participant IR as DateInviteRepository
    participant ILR as DateInviteLocationRepository
    participant DB as PostgreSQL

    C->>EP: POST date-invites body InviteCreate
    Note over EP: schema validate_schedule<br/>end 晚於 start 且 expires_at 與 end 皆晚於現在<br/>locations 不可重複 location_id
    EP->>IS: create_invite host_user_id obj_in
    loop 每個候選地點
        IS->>LR: get_by_host_and_id 限本人且未軟刪除
        alt 找不到
            IS-->>EP: NotFoundError 找不到地點
        end
    end
    IS->>IR: create 寫入 DateInvite status 預設 open
    loop 每個候選地點依序
        IS->>ILR: create invite_id location_id custom_message sort_order
    end
    IS->>IR: get_by_host_and_id 經 _get_read 重載完整關聯
    IS->>IS: InviteRead.model_validate
    IS->>DB: session.commit 唯一一次
    IS-->>EP: InviteRead
    EP-->>C: ResponseSchema InviteRead
```

- commit 由 `DateInviteService.create_invite` 負責，Repository 只 flush；沒有 Use Case。
- 日期時間規則在 `InviteCreate.validate_schedule`：`available_end_at > available_start_at`、`expires_at > now_utc()`、`available_end_at > now_utc()`，三個時間欄位皆為 `AwareDatetime`（須含時區）。
- 權限：候選地點以 `get_by_host_and_id(host_user_id, location_id)` 查詢，只能選自己且未軟刪除的 `DateLocation`；查無者一律 `NotFoundError`。
- `DateInviteLocation` 有 `(invite_id, location_id)` 唯一約束；`sort_order` 依清單順序從 0 起算。
- `style` 預設 `DateInviteStyle.NORMAL`，`style_extra` 為 JSONB，Service 只原樣存入。
- Redis：此路徑不直接使用，僅 router 層 `require_module` 會檢查模組全域開關。

## 2. Host 編輯邀請與候選地點
`PATCH /v1/date-invites/{invite_id}`、`PATCH /v1/date-invites/{invite_id}/locations`、`POST /v1/date-invites/{invite_id}/locations`、`DELETE /v1/date-invites/{invite_id}/locations/{invite_location_id}`、`DELETE /v1/date-invites/{invite_id}`。全部先鎖父邀請，僅 `open` 才可改（刪除邀請不檢查狀態）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant IS as DateInviteService
    participant IR as DateInviteRepository
    participant ILR as DateInviteLocationRepository
    participant RR as DateInviteResponseRepository
    participant DB as PostgreSQL

    C->>EP: PATCH 或 POST 或 DELETE 邀請相關路徑
    EP->>IS: update_invite 等方法
    IS->>IR: get_by_host_and_id_for_update FOR UPDATE of DateInvite
    alt 找不到或非本人
        IS-->>EP: NotFoundError 找不到該約會邀請任務
    end
    alt status 不是 open
        IS-->>EP: BusinessError 此任務已定案
    end
    alt update_invite
        IS->>IS: 檢查 end 晚於 start 且改 end 時須晚於現在
        IS->>IS: _assert_responses_within_window 已回覆時段不可落在新區間外
        IS->>IR: update_instance
    else add_invite_location
        IS->>ILR: list_by_invite 檢查是否重複
        IS->>ILR: create sort_order 為目前筆數
        IS->>IS: session.expire_all
    else remove_invite_location
        IS->>ILR: list_by_invite 至少需保留 1 筆
        IS->>RR: exists_by_selected_location 已有訪客選擇則拒絕
        IS->>ILR: delete
    else update_invite_locations
        IS->>ILR: get_by_invite_and_id 逐筆更新 custom_message
        IS->>ILR: reorder 整批覆寫 sort_order
    end
    IS->>IS: _get_read 重載並組 InviteRead
    IS->>DB: session.commit
    IS-->>EP: InviteRead
    EP-->>C: ResponseSchema InviteRead
```

- commit 由 `DateInviteService` 各方法在結尾各自 `commit()` 一次。
- 鎖與並行：`get_by_host_and_id_for_update` 使用 `with_for_update(of=DateInvite)` 加 `populate_existing=True`；註解（`_get_authorized_invite_for_update`）說明與訪客提交、定案共用同一把父列鎖，避免「檢查→寫入」被訪客提交交錯（M-B18-01）。
- `update_invite_locations` 的 `order` 必須是該邀請全部候選地點 id 的排列，否則 `BusinessError`；`locations` 與 `order` 至少需提供一項（schema 驗證）。
- `InviteUpdate` 的 `title`、`available_start_at`、`available_end_at`、`expires_at`、`style` 不可明確傳 `null`（`reject_explicit_null_fields`），`style_extra` 可傳 `null` 清空。
- `DELETE /v1/date-invites/{invite_id}`：`get_by_host_and_id_for_update` 後 `soft_delete`，commit；訪客 token 查詢帶 `DateInvite.deleted_at.is_(None)`，因此軟刪除後所有訪客 token 失效（見第 3 節）。
- 訪客管理：`POST /{invite_id}/guests` 以 `generate_secure_token()` 產生 token 建立 `DateInviteGuest`（預設 `pending`）；`DELETE /{invite_id}/guests/{guest_id}` 於邀請已 `finalized` 且訪客為 `responded`／`confirmed` 時拒絕，否則刪除（`DateInviteGuest.response` 為 `cascade="all, delete-orphan"`）。兩者同樣先鎖父邀請。
- 錯誤處理：皆為 `NotFoundError`／`BusinessError`，向上傳遞由 `get_db()` 回滾。

## 3. 訪客檢視與回覆（公開、免登入）
`GET /v1/date-invites/guest/view`、`POST /v1/date-invites/guest/response`、`POST /v1/date-invites/guest/rsvp`，token 由 `X-Guest-Token` header 帶入（長度 1 到 255）。

```mermaid
sequenceDiagram
    participant G as Guest
    participant RL as RateLimitDep
    participant EP as Endpoint
    participant GS as DateInviteGuestService
    participant GR as DateInviteGuestRepository
    participant RR as DateInviteResponseRepository
    participant DB as PostgreSQL

    G->>EP: POST guest/response header X-Guest-Token
    EP->>RL: DateInviteGuestRateLimitDep bucket date_invite_guest
    Note over RL: Redis sliding window 依 IP<br/>Redis 異常則 fail-closed 拋 RateLimitError
    EP->>GS: submit_response token payload
    GS->>GR: get_by_token for_update True
    GR->>DB: 先 SELECT id FOR UPDATE of DateInvite 再載入 guest invite locations response
    alt token 無效或邀請已軟刪除
        GS-->>EP: NotFoundError 邀請連結無效
    end
    alt invite.status 不是 open
        GS-->>EP: BusinessError 已定案請改用確認出席
    end
    alt now_utc 晚於 expires_at
        GS-->>EP: BusinessError 邀請已過期
    end
    alt attending 為 False
        GS->>RR: upsert_for_guest 清空 selected_location_id 與 selected_time_slots 保留 message
        GS->>GR: update_instance status 改 withdrawn
    else attending 為 True
        GS->>GS: get_by_invite_and_id 驗證地點屬於此邀請
        GS->>GS: 每個時段 date 須在可赴約區間內 TPE 日曆日
        GS->>RR: upsert_for_guest 覆寫選擇
        GS->>GR: update_instance status 改 responded
    end
    GS->>GS: _commit_view 先 get_view 組回傳再 commit
    GS->>DB: session.commit
    GS-->>EP: GuestViewRead
    EP-->>G: ResponseSchema GuestViewRead
```

- 公開路徑：`guest_router` 掛在 `/v1/date-invites/guest`，位於 `require_module` 的 `date_invite_router` 之外；Header token 而非 URL，註解說明是避免寫入 access log（M-010）。
- Rate limit：`DateInviteGuestRateLimitDep` 使用 `_make_rate_limiter(bucket="date_invite_guest")`，key 為 `rate_limit:date_invite_guest:{ip}`，三個訪客端點共用同一 bucket；預設 60 次／60 秒（`app/core/config.py`），測試模式覆寫為 10000 次。超限或 Redis 異常皆拋 `RateLimitError`。
- 冪等與覆寫：`DateInviteResponseRepository.upsert_for_guest` 依 `guest_id` 查詢，存在則 `update_instance`、否則 `create`；`date_invite_responses` 有 `uq_date_invite_responses_guest` 唯一約束。訪客可在 `open` 且未過期期間重複覆寫。
- 鎖：`get_by_token(for_update=True)` 先鎖父 `DateInvite` 再以新查詢載入關聯（註解：避免等鎖後仍用舊快照）；`get_view` 為唯讀，不鎖。
- commit 由 `DateInviteGuestService` 的 `_commit_view` 負責：先在持鎖狀態建好回傳再 `commit()`（註解：避免提交後被刪除使已成功寫入的請求變 404）。
- 請求驗證（`GuestResponseSubmit.validate_attending_payload`）：`attending=True` 必須有 `selected_location_id` 與至少一筆 `selected_time_slots`（最多 10 筆）；`attending=False` 不可帶這兩者；`message` 最長 500。
- `GET .../view`：`get_view` → `_build_view`，`view` 由 `_resolve_view` 決定，詳見第 5 節。
- `POST .../rsvp`（`rsvp`）：要求邀請已 `finalized`、`finalized_date` 不為 None、`today_tpe()` 不晚於 `finalized_date`；依 `attending` 把訪客 status 設為 `confirmed` 或 `withdrawn`。不檢查 `expires_at`、不檢查訪客原本的 status，也不寫 `DateInviteResponse`。

## 4. 定案（FinalizeDateInviteUseCase）
`POST /v1/date-invites/{invite_id}/finalize`，body 為 `FinalizeRequest`（`location_id` 為 `date_invite_locations.id`、`finalized_date`、`finalized_period`）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant UC as FinalizeDateInviteUseCase
    participant IS as DateInviteService
    participant IR as DateInviteRepository
    participant ILR as DateInviteLocationRepository
    participant GR as DateInviteGuestRepository
    participant DB as PostgreSQL

    C->>EP: POST invite_id finalize
    EP->>UC: execute host_user_id invite_id payload
    UC->>IS: _finalize_invite_uncommitted
    IS->>IR: get_by_host_and_id_for_update 鎖父邀請
    alt 找不到
        IS-->>UC: NotFoundError
    end
    alt status 不是 open
        IS-->>UC: BusinessError 此任務已定案
    end
    IS->>IS: 在 invite.locations 找 payload.location_id
    alt 地點不屬於此任務
        IS-->>UC: NotFoundError 選擇的地點不屬於此任務
    end
    IS->>IS: finalized_date 須在可赴約區間 TPE 日曆日內
    IS->>ILR: mark_finalized 先清舊 is_finalized 再標新筆並寫 location_snapshot
    IS->>IR: update_instance status finalized 與 finalized_date finalized_period
    loop 每位 responded 訪客
        alt 選擇地點與時段皆吻合定案結果
            IS->>GR: update_instance status 改 confirmed
        end
    end
    IS->>IR: get_by_host_and_id 重載完整關聯
    IS-->>UC: DateInvite ORM
    UC->>UC: InviteRead.model_validate
    UC->>DB: session.commit 唯一一次
    UC-->>EP: InviteRead
    EP-->>C: ResponseSchema InviteRead
```

- commit 由 `FinalizeDateInviteUseCase.execute` 負責，且只 commit 一次；定案規則全部在 `DateInviteService._finalize_invite_uncommitted`（只 flush），Use Case 只做交易邊界。
- 鎖與冪等：先 `get_by_host_and_id_for_update` 鎖父邀請，與訪客提交共用同一把鎖；第二次定案因 `status != open` 得到 `BusinessError`，所以不可重複定案。資料庫層另有 `uq_date_invite_locations_finalized_per_invite` partial unique index，保證同一邀請至多一筆 `is_finalized`。
- `mark_finalized` 分兩個 UPDATE（先清舊、再標新），註解說明是避免 partial unique index 在單一語句內衝突；同時寫入 `LocationRead` 的 `location_snapshot`（JSONB）。
- 自動確認條件：訪客 `status == responded`、`response` 不為 None、`selected_location_id == location_link.id`，且 `{"date": iso, "period": value}` 在 `selected_time_slots` 內。其餘 `responded` 訪客維持原狀，等待 rsvp。
- 訪客端顯示定案地點時優先用 `location_snapshot`，沒有才退回即時 `location`（`_build_view` 與 `InviteLocationRead.prefer_finalized_snapshot`）。
- Redis：不使用（除 router 層 `require_module`）。錯誤：全部 `NotFoundError`／`BusinessError`，未 commit 則由 `get_db()` 回滾。

## 5. 邀請與訪客生命週期狀態機
資料來源：`DateInviteStatus`、`DateInviteGuestStatus`（`app/shared/constants.py`）、`DateInviteService`、`DateInviteGuestService`。

```mermaid
stateDiagram-v2
    state "DateInvite" as INV {
        [*] --> open : create_invite
        open --> finalized : Host finalize
        open --> [*] : delete_invite 軟刪除
        finalized --> [*] : delete_invite 軟刪除
    }
```

```mermaid
stateDiagram-v2
    [*] --> pending : add_guest
    pending --> responded : submit_response attending True 且邀請 open 未過期
    pending --> withdrawn : submit_response attending False
    responded --> responded : submit_response 覆寫
    responded --> withdrawn : submit_response attending False
    withdrawn --> responded : submit_response attending True 且邀請仍 open
    responded --> confirmed : finalize 且地點與時段吻合
    pending --> confirmed : rsvp attending True 邀請已 finalized
    responded --> confirmed : rsvp attending True
    pending --> withdrawn : rsvp attending False
    responded --> withdrawn : rsvp attending False
    confirmed --> withdrawn : rsvp attending False
    withdrawn --> confirmed : rsvp attending True
    confirmed --> confirmed : rsvp attending True
```

訪客端 `GuestView`（由 `_resolve_view`／`_resolve_finalized_view` 決定，前端只依 `view` 切換畫面）：

```mermaid
flowchart TD
    A[get_view] --> B{invite.status 是 finalized}
    B -- 否 --> C{now_utc 晚於 expires_at}
    C -- 是 --> E1[expired]
    C -- 否 --> D{guest.status 是 withdrawn}
    D -- 是 --> W1[withdrawn]
    D -- 否 --> F1[form]
    B -- 是 --> G{finalized_date 是 None}
    G -- 是 --> X[BusinessError 任務狀態異常]
    G -- 否 --> H{today_tpe 晚於 finalized_date}
    H -- 是 --> T[trip_recap]
    H -- 否 --> I{guest.status}
    I -- confirmed --> FC[finalized_confirmed]
    I -- withdrawn --> W2[withdrawn]
    I -- 其他 --> FR[finalized_rsvp]
```

- 邀請狀態只有 `open`、`finalized` 兩個值；程式中未讀到 `finalized` 轉回 `open` 的路徑。「過期」不是 DB 狀態，而是 `now_utc() > expires_at` 在 `_resolve_view` 與 `submit_response` 即時判斷。
- 訪客狀態轉換中，`submit_response` 只在邀請 `open` 時可用、`rsvp` 只在邀請 `finalized` 時可用；兩者都不檢查訪客當前 status，所以上圖列出的是「程式碼允許的轉換」（含 `pending -> confirmed`、`withdrawn -> confirmed`），與 `CONTEXT.md` 描述的主線流程相比範圍較寬，見「觀察」。
- 訪客的「回覆資料」與 status 分離：`DateInviteResponse` 沒有 agreed 欄位，是否同意完全看 `DateInviteGuest.status`。

## 6. 地點庫管理（DateLocation）
`POST /v1/date-invites/locations/`、`GET /v1/date-invites/locations/`（分頁，預設 20，最大 100）、`PATCH /v1/date-invites/locations/{location_id}`、`DELETE /v1/date-invites/locations/{location_id}`。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant LS as DateLocationService
    participant FS as FileService
    participant LR as DateLocationRepository
    participant DB as PostgreSQL

    C->>EP: POST 或 PATCH locations
    EP->>LS: create_location 或 update_location
    opt update_location
        LS->>LR: get_by_host_and_id 限本人且未軟刪除
        alt 找不到
            LS-->>EP: NotFoundError 找不到該地點
        end
    end
    opt body 帶 image_file_id 且不為 null
        LS->>FS: get_referenceable_file_for_update
        FS->>DB: SELECT FileResource FOR UPDATE
        alt 檔案不存在或屬於他人且非 library
            FS-->>LS: NotFoundError 找不到該圖片檔案
        end
    end
    LS->>LR: create 或 update_instance
    LS->>LS: LocationRead.model_validate
    LS->>DB: session.commit
    LS-->>EP: LocationRead
    EP-->>C: ResponseSchema LocationRead
```

- commit 由 `DateLocationService` 各方法負責；`FileService` 是允許的跨 feature 依賴。
- 圖片引用先鎖 `FileResource`：註解說明與 Admin purge 並行時由鎖決定先後（L-026），且只能引用自己的檔案或 `FilePurpose.LIBRARY` 素材（M-009），他人與不存在的 id 回相同 404。
- 列表：`list_locations` → `paginate_by_host`，依 `created_at`、`id` 倒序，過濾 `deleted_at IS NULL`。
- 刪除：`delete_location` 為 `soft_delete`；`DateInviteLocation.location_id` 外鍵為 `ondelete="CASCADE"`（硬刪除才會觸發），軟刪除不影響既有候選地點列。
- 地點庫修改不改變已定案邀請的顯示（使用 `location_snapshot`）；未定案邀請的訪客端 `GuestInviteLocationRead` 讀即時 `location`。
- `LocationUpdate` 有 `model_validator`（`reject_explicit_null_fields` 之用途，細節我只讀到 import 與欄位，見待確認）。
- `DateLocationRepository.list_referenced_file_ids`、`file_bound_exists` 供檔案綁定／孤兒判斷使用（實際呼叫端未讀）。

## 觀察（非圖）
- `app/features/date_invite/services/date_invite_service.py:52-54`、`:67-75`：`create_invite` 在 `for` 迴圈內逐筆呼叫 `location_repo.get_by_host_and_id` 與 `invite_location_repo.create`；`:121-128` 的 `update_invite_locations` 迴圈內逐筆 `get_by_invite_and_id`／`update_instance`；`app/features/date_invite/repositories/date_invite_location_repo.py:35-40` 的 `reorder` 迴圈內逐筆 UPDATE。AGENTS.md 有「Never query in a loop」。
- `app/features/date_invite/use_cases/finalize_date_invite_use_case.py:18`：Use Case 呼叫 `DateInviteService._finalize_invite_uncommitted`（底線私有方法）；AGENTS.md 明文允許 `_..._uncommitted` 供 Use Case 組合，僅陳述此事實。
- `app/api/v1/endpoints/date_invite/guest.py:11-18`（`GuestTokenHeader` `max_length=255`）與 `app/features/date_invite/models/date_invite_guest.py:37`（`token` 為 `String(64)`）上限不同。
- `app/features/date_invite/services/date_invite_service.py:88-106`：`update_invite` 不檢查更新後 `expires_at` 是否晚於現在；`InviteCreate.validate_schedule` 在建立時有此檢查（`app/features/date_invite/schemas/invite_schema.py`）。
- `app/features/date_invite/services/date_invite_guest_service.py:96-109`：`rsvp` 不檢查訪客當前 status，`pending` 或 `withdrawn` 訪客也能轉為 `confirmed`；`CONTEXT.md` 描述為 `responded` 之後才進入 `confirmed`／`withdrawn`（且 `constants.py` 註解稱 `WITHDRAWN` 可從 `pending`／`responded`／`confirmed` 轉入）。
- `app/features/date_invite/services/date_invite_guest_service.py:143`、`:160`：兩處 `# type: ignore[arg-type]`。
- `app/features/date_invite/services/date_invite_service.py:210`：`add_guest` 手動 `guest.response = None` 以避開 `lazy="raise"`，註解已說明原因。
- `app/features/date_invite/services/date_invite_service.py:164`：`add_invite_location` 使用 `session.expire_all()`，註解已說明原因。
- `app/features/date_invite/services/date_invite_guest_service.py:113`：`_commit_view` 在 `commit()` 前先呼叫 `get_view`，此處 `get_view` 會再次以 token 查詢（額外一次 SELECT），屬刻意設計（註解）。

## 待確認
- `app/features/date_invite/schemas/location_schema.py`、`guest_schema.py` 只用 grep 看欄位定義，未完整讀取；`LocationUpdate` 的 `model_validator`（約 `location_schema.py:32`）具體檢查內容未確認。
- `app/api/v1/docs/date_invite/*.py` 的說明文字未完整讀取，僅 grep 確認未出現 Turnstile；訪客端是否需要 Turnstile 未在程式碼中看到。
- `app/use_cases/file/admin_file_use_case.py` 如何使用 `DateLocationRepository.file_bound_exists`／`list_referenced_file_ids` 只從 grep 得知有引用，未讀內文。
- `ModuleAvailabilityService.ensure_available` 的實作、`get_client_ip` 如何取得 IP（是否信任 proxy header）未讀。
- `get_db()` 回滾行為與 `BaseRepository._save_to_db` 內部 flush 細節依 AGENTS.md 描述，未逐行核對。
- 測試（`tests/`）未讀，未確認上述狀態轉換是否有測試覆蓋。
