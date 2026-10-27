<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：user

- 本 feature 的表：`system_modules`、`user_module_access`、`user_profiles`、`user_roles`、`user_social_accounts`、`users`
- 跨 feature 參照（僅列主鍵）：無

```mermaid
erDiagram
    system_modules {
        INTEGER id PK "主鍵ID"
        VARCHAR(50) code UK "模組代碼 (EXERCISE_LIB, FOOD_LIB, BODY_METRIC, DIET_LOG, WORKOUT_LOG, FILES, NOTE, FINANCE, CHAT, DATE_INVITE, IMAGE_TOON, FITNESS_COACHING, FOOD_RECOMMENDATION)"
        VARCHAR(50) name "模組顯示名稱"
        TEXT description "模組描述與功能說明"
        BOOLEAN is_active "全域啟用狀態 (False則所有人不可用)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    user_module_access {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "申請者ID"
        INTEGER module_id FK "模組ID"
        VARCHAR(20) status "狀態 (pending/active/rejected/revoked)"
        VARCHAR(255) admin_note "管理員審核備註"
        TIMESTAMP_WITH_TIME_ZONE expired_at "授權到期日 (NULL 表示永久有效)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    user_profiles {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK, UK "關聯使用者ID (一對一)"
        VARCHAR(50) nickname "暱稱"
        TEXT purpose "申請用途/個人簡介"
        VARCHAR(10) gender "性別 (M/F/O)"
        DATE birthday "生日"
        VARCHAR(2048) avatar_url "大頭貼連結"
        INTEGER carbs_ratio "預設碳水比例(%)"
        INTEGER protein_ratio "預設蛋白質比例(%)"
        INTEGER fat_ratio "預設脂肪比例(%)"
        VARCHAR(64) goal_type "飲食目標 (cut/maintain/bulk)"
        INTEGER calorie_offset "熱量缺口預設值 (kcal，負=減重/正=增重)"
        NUMERIC(6__2) target_weight_kg "目標體重 (kg)"
        JSONB preferences "使用者 UI 偏好（模組化 JSON，非業務 profile）"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    user_roles {
        INTEGER id PK "主鍵ID"
        VARCHAR(50) name UK "角色代碼 (如: admin, user)"
        VARCHAR(50) display_name "顯示名稱 (如: 管理員, 一般會員)"
        BOOLEAN is_default "是否為新註冊預設角色"
        JSON permissions "權限清單 (JSON Array)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    user_social_accounts {
        INTEGER id PK
        INTEGER user_id FK
        VARCHAR(50) provider "如: google"
        VARCHAR(255) provider_id "第三方唯一識別碼 (sub)"
        VARCHAR(255) email "第三方回傳的信箱(備查)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    users {
        INTEGER id PK "主鍵ID"
        UUID user_uuid UK "公開唯一識別碼 (UUID)"
        VARCHAR(100) email UK "電子信箱"
        VARCHAR(50) username UK "使用者帳號 (可選)"
        VARCHAR(255) password_hash "密碼雜湊 (第三方登入可為空)"
        BOOLEAN is_active "帳號狀態 (啟用/停用)"
        INTEGER role_id FK "所屬角色ID"
        INTEGER permission_epoch "權限版本號；管理員變更 role/module/status 時遞增"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    user_module_access }o--|| system_modules : "module_id"
    user_module_access }o--|| users : "user_id"
    user_profiles |o--|| users : "user_id"
    user_social_accounts }o--|| users : "user_id"
    users }o--|| user_roles : "role_id"
```
