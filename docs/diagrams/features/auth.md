# auth 功能流程
來源檔案：
- `CONTEXT.md`
- `AGENTS.md`
- `docs/adr/0001-module-access-in-jwt-with-redis-reauth.md`（前 30 行）
- `docs/adr/0004-httponly-cookie-authentication.md`（前 40 行）
- `app/api/v1/endpoints/auth.py`
- `app/api/v1/endpoints/user.py`（僅 `register` 段）
- `app/features/auth/types.py`
- `app/features/auth/constants.py`
- `app/features/auth/schemas/auth_schema.py`（僅 class 與欄位定義摘要）
- `app/features/auth/services/auth_service.py`
- `app/features/auth/services/token_service.py`
- `app/features/auth/services/email_verification_service.py`
- `app/features/auth/services/pending_registration_store.py`
- `app/features/auth/services/email_sender.py`
- `app/features/auth/services/user_provisioning_service.py`
- `app/features/auth/services/google_oauth_service.py`
- `app/features/auth/services/permission_epoch_service.py`
- `app/features/auth/services/turnstile_service.py`
- `app/features/auth/use_cases/complete_registration_use_case.py`
- `app/features/auth/use_cases/social_login_use_case.py`
- `app/api/dependencies/guards/auth.py`
- `app/api/dependencies/guards/rate_limit.py`
- `app/core/rate_limit.py`（僅開頭 80 行）
- `app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`（僅以 grep 確認 provider 名稱與組裝）

## 概觀
`auth` 負責身分建立與驗證：Email 註冊與驗證、登入／登出、token 簽發與換證、Google OAuth。使用者自我管理與管理員操作屬 `user` feature。
外部服務：Resend（寄驗證信）、Cloudflare Turnstile（人機驗證）、Google OAuth（授權、token 交換、userinfo）。
Redis key 類型：`pending_reg:{token}`、`pending_reg_email:{email}`、`pending_reg_username:{username}`（待驗證註冊）、`token_blacklist:{jti}`、`permission_epoch:{user_id}`、`oauth_pkce:{state}`、`rate_limit:{scope}:{ip}`。
Web Session 只使用 HttpOnly Cookie（`access_token`、`refresh_token`），JSON 回應不帶 JWT（ADR-0004）。

## 1. 註冊與 Email 驗證
`POST /v1/users/register`（入口在 `user.py`，邏輯在 auth 的 `EmailVerificationService`）、`POST /v1/auth/complete-registration`、`POST /v1/auth/resend-verification`。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant TS as TurnstileService
    participant EV as EmailVerificationService
    participant PS as PendingRegistrationStore
    participant DB as PostgreSQL
    participant RS as Resend

    FE->>EP: POST register
    EP->>EP: RegisterRateLimitDep
    EP->>TS: verify turnstile_token
    EP->>EV: register_user_with_email_verification
    EV->>DB: get_registration_conflicts
    alt email 或 username 已存在
        EV-->>FE: ConflictError
    end
    EV->>PS: generate_token
    EV->>PS: reserve_registration
    Note over PS: WATCH 與 MULTI 原子寫入三把 key，TTL 為 EMAIL_VERIFICATION_EXPIRE_HOURS
    alt Redis 已有相同 email 或 username 待驗證
        PS-->>EV: PendingRegistrationConflict
        EV-->>FE: ConflictError
    end
    EV->>RS: send_verification_email 含 verify_link
    EV-->>FE: 驗證信已寄出
```

- 註冊時尚未寫入 `users` 表，且**不收密碼**：Redis 只暫存 `email`、`username`。密碼在信箱驗證成功後的連結頁由本人設定（S3），避免他人以你的 Email 預先建立「密碼由他決定」的帳號。
- 驗證連結格式為 `{FRONTEND_URL}/verify?token=...`，token 為 `secrets.token_urlsafe(32)`。
- `reserve_registration` 以 WATCH／MULTI 樂觀鎖保證 email 與 username 兩個索引同時保留，競爭重試上限 20 次，超過拋 `RedisUnavailableError`。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant UC as CompleteRegistrationUseCase
    participant PS as PendingRegistrationStore
    participant UP as UserProvisioningService
    participant DB as PostgreSQL

    FE->>EP: POST complete-registration 帶 token 與本人設定的密碼
    EP->>EP: CompleteRegistrationRateLimitDep
    EP->>UC: execute token password
    UC->>PS: get_raw_by_token
    alt token 不存在或已過期
        UC-->>FE: AuthenticationError
    end
    UC->>DB: get_by_email
    alt email 已有帳號
        UC->>PS: delete
        Note over UC: 既有密碼與這次輸入相同 冪等成功 否則 ConflictError
        UC-->>FE: 註冊完成 或 ConflictError
    end
    UC->>DB: get_by_username
    alt username 已被使用
        UC-->>FE: ConflictError
    end
    UC->>UC: hash_password_async 衝突檢查通過後才雜湊
    UC->>UP: provision_new_user_uncommitted
    Note over UP,DB: Role 預設模組 Profile 只 flush
    UC->>DB: commit 一次
    UC->>PS: delete 三把 key
    UC-->>FE: 註冊完成 請至登入頁登入
```

- `CompleteRegistrationUseCase` 擁有唯一 `commit()`；`UserProvisioningService` 只 flush（與 Email／OAuth 共用）。
- 若建帳撞 DB unique（`IntegrityError`），走 `_resolve_unique_conflict`：rollback 後依 email／username 判定冪等成功（既有帳號密碼與這次輸入相同）或 `ConflictError`。
- 註冊完成後不自動登入，前端需導向登入頁。
- pending 資料若是升級前寫入而帶有 `password_hash`，`parse_registration_data` 只取 `email`／`username`，舊密碼雜湊一律忽略；`rotate_registration_token`（重寄驗證信）會順便以乾淨格式重寫。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant TS as TurnstileService
    participant EV as EmailVerificationService
    participant PS as PendingRegistrationStore
    participant RS as Resend
    participant BG as BackgroundTasks

    FE->>EP: POST resend-verification 帶 email
    EP->>EP: ResendVerificationRateLimitDep
    EP->>TS: verify turnstile_token
    EP->>EV: prepare_resend_verification
    EV->>PS: get_token_by_email
    opt 存在待驗證 token
        EV->>PS: rotate_registration_token
        Note over PS: 原子刪舊 token 建新 token 並更新兩個索引
    end
    EV-->>EP: 新驗證連結 或 None
    opt 有新驗證連結
        EP->>BG: add_task send_verification_link
    end
    EP-->>FE: 一律回傳相同訊息
    opt 有新驗證連結 回應送出後
        BG->>EV: send_verification_link
        EV->>RS: send_verification_email 新連結
    end
```

- 防枚舉：無論 email 是否有待驗證資料，回應皆為「若該信箱有待驗證的註冊資料，系統已寄出驗證信」。
- 重發會換發新 token，舊連結隨即失效。
- 重寄的寄信操作交給 `BackgroundTasks`，上游寄信失敗仍記錄例外，不改變已送出的統一 200 回應；首次註冊寄信則同步等待，失敗時釋放該次保留。

```mermaid
stateDiagram-v2
    [*] --> Pending: reserve_registration 成功
    Pending --> Pending: resend 換發 token 並重置 TTL
    Pending --> Verified: complete-registration 建帳並 commit 後 delete
    Pending --> Verified: 驗證時 email 已存在 冪等 delete
    Pending --> Expired: TTL 到期 Redis 自動移除
    Pending --> Pending: verify 遇 username 衝突 ConflictError 資料保留
    Verified --> [*]
    Expired --> [*]
```

- `Pending` 對應三把 key 同時存在；`delete` 僅在索引仍指向該 token 時才刪除。
- `Pending --> Pending`（username 衝突）依程式碼推導：`CompleteRegistrationUseCase.execute` 在該分支只拋錯，未呼叫 `delete`。

## 2. 登入、刷新 token、登出
`POST /v1/auth/login`、`POST /v1/auth/refresh`、`POST /v1/auth/logout`；受保護 endpoint 由 `AccessTokenCookie` + `get_current_user` 驗證。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant TS as TurnstileService
    participant AS as AuthService
    participant DB as PostgreSQL

    FE->>EP: POST login
    EP->>EP: LoginRateLimitDep
    EP->>TS: verify turnstile_token
    EP->>AS: login
    AS->>DB: get_by_username
    AS->>AS: verify_password_async
    Note over AS: 帳號不存在仍比對 _DUMMY_PASSWORD_HASH
    alt 帳號不存在或密碼錯誤
        AS-->>FE: AuthenticationError 帳號或密碼錯誤
    end
    alt is_active 為 false
        AS-->>FE: AuthenticationError 帳號已被停用
    end
    AS->>AS: build_token_for_user
    Note over AS: access 含 role modules perm_epoch，refresh 只含 sub uid
    AS-->>EP: AuthTokens
    EP->>EP: _set_auth_cookies
    EP-->>FE: AuthSessionRead 不含 JWT
```

- Cookie 屬性：`httponly=True`、`samesite="lax"`、`secure` 僅在 `MODE == "production"`；`max_age` 分別取 JWT 設定的 access 分鐘與 refresh 天數。
- login 不讀 Redis；簽發時直接把 DB 的 `user.permission_epoch` 寫入 access token 的 `perm_epoch`。
- 登入流程沒有 commit（只讀）。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant GD as AccessTokenCookie
    participant AS as AuthService
    participant PE as PermissionEpochService
    participant RD as Redis

    FE->>EP: 任一受保護 API 帶 access_token Cookie
    EP->>GD: 讀取 Cookie
    alt 無 access_token 但有 refresh_token
        GD-->>FE: TokenExpiredError 憑證已過期
    end
    GD->>AS: get_current_user
    AS->>AS: decode_access_token
    AS->>RD: EXISTS token_blacklist jti
    alt jti 在黑名單
        AS-->>FE: TokenExpiredError 憑證已失效
    end
    AS->>PE: get_current_for_validation
    PE->>RD: GET permission_epoch user_id
    Note over PE,RD: miss 時查 DB 並 SET NX 回填
    alt token 的 perm_epoch 小於目前 epoch
        AS-->>FE: TokenExpiredError 權限已變更
    end
    AS-->>EP: TokenUser
    Note over AS,RD: Redis 例外一律 RedisUnavailableError fail-closed
```

- 兩層撤銷：JTI 黑名單只作廢單張 token；permission epoch 作廢該使用者所有舊 `perm_epoch` 的 token（ADR-0001）。
- epoch 由管理員變更 Module／Role／帳號狀態時 bump（`prepublish_epoch` 於 commit 前、`repair_epoch` 於 commit 後），該寫入端不在 auth feature 內，本圖僅畫驗證端。
- 前端收到 `TokenExpiredError` 後應呼叫 refresh 或重新登入。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant AS as AuthService
    participant DB as PostgreSQL
    participant RD as Redis

    FE->>EP: POST refresh 帶 refresh_token Cookie
    alt 缺少 refresh_token Cookie
        EP-->>FE: AuthenticationError
    end
    EP->>AS: refresh_token
    AS->>AS: decode_refresh_token
    AS->>DB: get_full_by_id 重查最新權限
    alt 使用者不存在 或 已停用 或 uuid 不一致
        AS-->>FE: AuthenticationError
    end
    AS->>RD: SET NX token_blacklist 舊 refresh jti
    alt SET NX 失敗
        AS-->>FE: AuthenticationError 已登出
    end
    AS->>AS: build_token_for_user 新 jti 與最新 perm_epoch
    AS-->>EP: AuthTokens
    EP->>EP: _set_auth_cookies
    EP-->>FE: AuthSessionRead
```

- 換證會輪轉：舊 refresh JTI 以 `SET NX` 原子佔用（防併發重複換證），TTL 為剩餘有效秒數；DB 讀取與帳號檢查在 claim 之前完成。
- 舊 access token 不因 refresh 而復活；若原因是權限變更，refresh 後新 token 才帶新的 `perm_epoch`。
- Redis 錯誤於 claim 時拋 `RedisUnavailableError`。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant AS as AuthService
    participant RD as Redis

    FE->>EP: POST logout 帶兩個 Cookie
    alt 只有 access_token 沒有 refresh_token
        EP-->>FE: AuthenticationError 認證 Cookie 不完整
    end
    EP->>AS: logout
    loop access 與 refresh 各一次
        AS->>AS: decode 取 jti 解碼失敗則略過
        AS->>RD: SETEX token_blacklist jti 最多重試 3 次
    end
    alt 任一 jti 寫入仍失敗
        AS-->>FE: LogoutRevocationError 不清除 Cookie
    end
    EP->>EP: _clear_auth_cookies
    EP-->>FE: 已成功登出
```

- 兩個 JTI 各自獨立嘗試，其一失敗不阻擋另一個，最後統一拋 `LogoutRevocationError`；撤銷失敗時 Cookie 不會被清除（ADR-0004）。
- 黑名單 TTL 與各 token 有效期一致，過期後 key 自動消失。
- 兩個 Cookie 都不存在時，logout 不呼叫 service，直接清 Cookie 並回成功（依 `logout` endpoint 分支推導）。
- `logout` endpoint 沒有注入 `CurrentUser`，也沒有 rate limit 與 Turnstile。

## 3. Google OAuth 登入
`GET /v1/auth/google/login`、`POST /v1/auth/google/callback`。使用 PKCE（S256），`code_verifier` 存於 Redis，前端只持有 `state`。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant GS as GoogleOAuthService
    participant RD as Redis
    participant GG as Google

    FE->>EP: GET google/login
    EP->>EP: GoogleOAuthLoginRateLimitDep
    alt 未設定 client_id
        EP-->>FE: ExternalServiceError
    end
    EP->>GS: get_authorization_url
    GS->>GS: 產生 code_verifier 與授權網址
    GS->>RD: SETEX oauth_pkce state 300 秒
    GS-->>EP: url 與 state
    EP-->>FE: authorization_url 與 state
    FE->>GG: 導向授權頁
    GG-->>FE: 帶 code 與 state 回到前端 callback 頁
```

- 前端需保存 `state`（schema 描述為存 sessionStorage）並於 callback 時帶回；`redirect_uri` 為 `{FRONTEND_URL}/auth/google/callback`。
- 此端點為 public，未使用 Turnstile。

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant EP as Endpoint
    participant UC as SocialLoginUseCase
    participant GS as GoogleOAuthService
    participant RD as Redis
    participant GG as Google
    participant DB as PostgreSQL

    FE->>EP: POST google/callback 帶 code 與 state
    EP->>EP: GoogleOAuthCallbackRateLimitDep
    EP->>UC: execute provider google
    UC->>GS: handle_callback
    GS->>RD: GETDEL oauth_pkce state
    alt state 無效或已過期
        GS-->>FE: AuthenticationError
    end
    GS->>GG: 以 code 與 code_verifier 換 access_token
    GS->>GG: 取得 userinfo
    Note over GS: 上游失敗為 GoogleOAuthUnavailableError，email 未驗證為 AuthenticationError
    GS-->>UC: OAuthUserInfo
    UC->>DB: get_by_provider 查 social account
    UC->>DB: 無綁定則 get_by_email
    Note over UC,DB: 綁定既有帳號或 provision_new_user_uncommitted，各自 commit
    UC->>DB: get_full_by_id
    UC->>UC: auth_service.build_token_for_user
    UC-->>EP: AuthTokens
    EP->>EP: _set_auth_cookies
    EP-->>FE: AuthSessionRead
```

```mermaid
stateDiagram-v2
    [*] --> 查綁定
    查綁定 --> 發token: 已有 social account 且帳號啟用
    查綁定 --> 拒絕: 帳號已停用 AuthenticationError
    查綁定 --> 查Email: 無綁定
    查Email --> 綁定既有: email 已有本地帳號且啟用
    查Email --> 拒絕: 帳號已停用 AuthenticationError
    查Email --> 建新帳號: email 不存在
    綁定既有 --> 發token: commit 成功
    建新帳號 --> 發token: commit 成功
    綁定既有 --> 重讀勝者: IntegrityError 競態
    建新帳號 --> 重讀勝者: IntegrityError 競態
    重讀勝者 --> 發token: 找到 social 或 email
    重讀勝者 --> 衝突: 都找不到 ConflictError
    發token --> [*]
    拒絕 --> [*]
    衝突 --> [*]
```

- `SocialLoginUseCase` 在各分支內自行 `commit()`：綁定既有帳號（`_link_social_to_existing_user`）與建新帳號（`_create_new_oauth_user`）各一次；單次請求只會走其中一條路徑。已有綁定時不寫入、不 commit。
- 新帳號：`username=None`、`password_hash=None`、`is_active=user_info.email_verified`，暱稱取 Google `name`，由 `UserProvisioningService.provision_new_user_uncommitted` 建立（預設角色、預設模組、Profile、social account）。
- 以 email 綁定既有帳號的前提是 Google 回傳 `email_verified` 為真（否則 `_build_oauth_user_info` 已拒絕）。
- 目前只支援 `provider == "google"`，其他值拋 `ExternalServiceError`。
- 發 token 沿用 `AuthService.build_token_for_user`，因此 `perm_epoch` 與 login 相同來源（DB）。

## 待確認
- 註冊 endpoint 位於 `app/api/v1/endpoints/user.py`，其他 `user.py` 內容未讀；掛載前綴已由 `app/api/v1/api.py:37`（`prefix="/users"`）確認為 `/v1/users`，前端 `authAPI.register` 呼叫的也是 `/v1/users/register`。
- `EMAIL_VERIFICATION_EXPIRE_HOURS`、`JWT` 有效期、各 rate limit 次數皆來自 `settings`，未讀設定檔，圖中未標數值。
- permission epoch 的 bump 與 `prepublish_epoch`／`repair_epoch` 呼叫端（`app/use_cases/admin/`）未讀，僅依 ADR 與 `PermissionEpochService` 描述。
- `TurnstileService.verify` 在 `settings.TURNSTILE_ENABLED` 為 false 時直接略過；圖中畫成一律呼叫。
- `ResendEmailSender` 在未設定 Resend API key 時只 log 不拋錯（呼叫端仍回「已寄出」）；圖中未標示。
- `provision_new_user_uncommitted` 內 `get_default_role`、`get_by_codes` 等 repo 細節未展開。
- `AuthSessionRead`／`UserInfo` 完整欄位只讀到 class 名稱與部分欄位，未逐一核對。
- `guards/rate_limit.py` 的 `RegisterRateLimitDep` 用於 `/user/register`；已確認存在，但 `user.py` 只讀了 `register` 一段。
