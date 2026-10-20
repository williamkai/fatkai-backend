<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：coaching

- 本 feature 的表：`coaching_invitations`、`coaching_relationships`、`training_override_sets`、`training_overrides`、`training_program_day_sets`、`training_program_days`、`training_programs`、`training_template_sets`、`training_templates`
- 跨 feature 參照（僅列主鍵）：`exercises`（fitness）、`users`（user）

```mermaid
erDiagram
    coaching_invitations {
        INTEGER id PK "主鍵ID"
        INTEGER coach_user_id FK "發出邀請的教練 User ID"
        VARCHAR(64) token_hash UK "邀請 token 的 SHA-256 hex（原 token 只在建立時顯示一次）"
        TIMESTAMP_WITH_TIME_ZONE expires_at "邀請到期時間"
        INTEGER consent_version "發出當下的同意文案版本"
        TIMESTAMP_WITH_TIME_ZONE revoked_at "撤銷時間 (NULL 代表未撤銷)"
        INTEGER accepted_by_user_id FK "接受邀請的學員 User ID"
        TIMESTAMP_WITH_TIME_ZONE accepted_at "接受時間 (NULL 代表尚未接受)"
        INTEGER relationship_id FK "接受後成立的指導關係ID"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    coaching_relationships {
        INTEGER id PK "主鍵ID"
        INTEGER coach_user_id FK "教練 User ID"
        INTEGER trainee_user_id FK "學員 User ID"
        INTEGER consent_version "學員同意時的同意文案版本"
        TIMESTAMP_WITH_TIME_ZONE ended_at "解除時間 (NULL 代表仍有效)"
        INTEGER ended_by_user_id FK "解除者 User ID（教練或學員）"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    training_override_sets {
        INTEGER id PK "主鍵ID"
        INTEGER override_id FK "所屬特別安排ID"
        INTEGER set_order "組數順序（同一容器內唯一）"
        INTEGER reps "目標次數"
        NUMERIC(8__2) weight "目標重量 (kg)"
        NUMERIC(3__1) rpe "目標 RPE (1-10)"
        INTEGER rest_seconds "目標組間休息秒數"
        VARCHAR(200) note "這一組的備註"
        INTEGER exercise_id FK "動作ID（只能是 Public Exercise）"
    }
    training_overrides {
        INTEGER id PK "主鍵ID"
        INTEGER relationship_id FK "所屬指導關係ID"
        DATE override_date "特別安排的臺北曆日"
        VARCHAR(100) title "標題"
        VARCHAR(200) note "特別安排的說明備註"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    training_program_day_sets {
        INTEGER id PK "主鍵ID"
        INTEGER day_id FK "所屬計畫日ID"
        INTEGER set_order "組數順序（同一容器內唯一）"
        INTEGER reps "目標次數"
        NUMERIC(8__2) weight "目標重量 (kg)"
        NUMERIC(3__1) rpe "目標 RPE (1-10)"
        INTEGER rest_seconds "目標組間休息秒數"
        VARCHAR(200) note "這一組的備註"
        INTEGER exercise_id FK "動作ID（只能是 Public Exercise）"
    }
    training_program_days {
        INTEGER id PK "主鍵ID"
        INTEGER program_id FK "所屬計畫ID"
        INTEGER weekday "ISO 星期（週一=1…週日=7）"
        VARCHAR(100) title "當天標題"
        VARCHAR(200) note "當天備註"
    }
    training_programs {
        INTEGER id PK "主鍵ID"
        INTEGER relationship_id FK "所屬指導關係ID"
        INTEGER version "內容版本"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    training_template_sets {
        INTEGER id PK "主鍵ID"
        INTEGER template_id FK "所屬模板ID"
        INTEGER set_order "組數順序（同一容器內唯一）"
        INTEGER reps "目標次數"
        NUMERIC(8__2) weight "目標重量 (kg)"
        NUMERIC(3__1) rpe "目標 RPE (1-10)"
        INTEGER rest_seconds "目標組間休息秒數"
        VARCHAR(200) note "這一組的備註"
        INTEGER exercise_id FK "動作ID（只能是 Public Exercise）"
    }
    training_templates {
        INTEGER id PK "主鍵ID"
        INTEGER coach_user_id FK "擁有者（教練）User ID"
        VARCHAR(100) title "模板標題"
        VARCHAR(200) note "模板備註"
        INTEGER version "內容版本"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    exercises {
        INTEGER id PK "主鍵ID"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    coaching_invitations }o--o| coaching_relationships : "relationship_id"
    coaching_invitations }o--o| users : "accepted_by_user_id"
    coaching_invitations }o--|| users : "coach_user_id"
    coaching_relationships }o--o| users : "ended_by_user_id"
    coaching_relationships }o--|| users : "coach_user_id"
    coaching_relationships }o--|| users : "trainee_user_id"
    training_override_sets }o--|| exercises : "exercise_id"
    training_override_sets }o--|| training_overrides : "override_id"
    training_overrides }o--|| coaching_relationships : "relationship_id"
    training_program_day_sets }o--|| exercises : "exercise_id"
    training_program_day_sets }o--|| training_program_days : "day_id"
    training_program_days }o--|| training_programs : "program_id"
    training_programs }o--|| coaching_relationships : "relationship_id"
    training_template_sets }o--|| exercises : "exercise_id"
    training_template_sets }o--|| training_templates : "template_id"
    training_templates }o--|| users : "coach_user_id"
```
