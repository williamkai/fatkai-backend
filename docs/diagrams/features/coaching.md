# coaching 功能流程

查讀日期：2026-10-20；基準：`29e77fd` 與本輪工作樹。本文依後端實作繪圖，涵蓋邀請、Coaching Relationship、訓練內容、學員預填與教練查閱 Workout Log。

來源檔案：

- `CONTEXT.md` 的 Coaching、[ADR-0011](../../adr/0011-coaching-relationship-authorization.md)。
- `app/api/v1/endpoints/coaching/`：`__init__.py`、`_guards.py`、`invitations.py`、`relationships.py`、`templates.py`、`programs.py`、`overrides.py`、`my_training.py`、`trainee_workout_logs.py`。
- `app/features/coaching/constants.py`、`schemas/training_schema.py`。
- `app/features/coaching/models/coaching_relationship.py`、`models/training_program.py`；完整資料關係見 [Coaching ER 圖](../er/coaching.md)。
- `app/features/coaching/services/`：`coaching_invitation_service.py`、`coaching_relationship_service.py`、`training_template_service.py`、`training_program_service.py`、`training_override_service.py`。
- `app/features/coaching/repositories/coaching_invitation_repo.py`、`coaching_relationship_repo.py`。
- `app/use_cases/coaching/`：`preview_invitation.py`、`accept_invitation.py`、`relationship_query.py`、`trainee_workout_logs.py`、`training_content_query.py`、`training_template_write.py`、`training_program_write.py`、`training_override_write.py`、`my_training.py`、`_training_views.py`。
- `app/api/v1/docs/coaching/invitations.py`、`my_training.py`。
- `app/api/v1/endpoints/fitness/workout.py`、`app/features/fitness/services/workout_service.py`（本人 Workout Log 保存入口）。
- [known-design](../../decisions/known-design-decisions.md) §59、§78、§79；相關測試入口見文末。

## 概觀與授權

Coach 與 Trainee 是一段有方向的 Coaching Relationship 中的雙方，不是新的 Role。教練可有多位學員，學員可有多位教練；同一有方向的 User 組合同時最多一段有效關係，兩人互相指導則是兩段不同方向的關係。

所有端點位於 `/v1/coaching` 並注入 `CurrentUser`，使用 Cookie 驗證。Module 守衛驗證請求者的能力，再由本人或有效關係限縮資料；`admin` 略過 Module 檢查，但仍須符合資料授權。

| 操作 | 請求者的 Module | 資料授權與額外檢查 |
|---|---|---|
| 建立 Coaching Invitation | `FITNESS_COACHING` | 發出者固定為本人 |
| 列出／撤銷邀請 | 只需登入 | 只限自己發出的邀請 |
| 預覽／接受邀請 | 只需登入 | 邀請有效、不是自己，並查 Coach 當下資格；非 admin 另查 `FITNESS_COACHING` 是否維護 |
| 列出／查看／解除關係 | 只需登入 | 必須是該關係的 Coach 或 Trainee |
| 建立／修改 Training Template、Training Program、Training Override | `FITNESS_COACHING`、`EXERCISE_LIB` | 模板限本人；計畫與特別安排限有效關係的 Coach；動作只接受存活的 Public Exercise |
| 讀取／刪除訓練內容 | `FITNESS_COACHING` | 模板限本人；計畫與特別安排限有效關係的 Coach |
| `my-training`／`workout-draft` | `WORKOUT_LOG` | 僅本人作為 Trainee 的有效關係；不查 Coach 當下資格 |
| 教練讀學員 Workout Log | `FITNESS_COACHING`、`WORKOUT_LOG` | 有效關係的 Coach；另查 Trainee 帳號與 `WORKOUT_LOG` 資格，依關係中的 Trainee owner 查資料 |

Module 撤銷只暫停 Coach 端能力，不解除關係；Trainee 仍可使用既有課表。解除關係則使雙方後續透過該關係讀取訓練內容或學員紀錄的請求失效，已保存的本人 Workout Log 不受影響。

## 1. 建立、預覽與接受 Coaching Invitation

`POST /v1/coaching/invitations` 由 `CoachingInvitationService.create` 建立並 commit 一次。每份邀請有效 7 天；資料庫只存 SHA-256 token hash，原 token 只在建立回應出現。待接受邀請上限為 20，建立前計數達上限回 409；並行計數可能略超過上限，屬 ADR-0011 接受的取捨。

前端分享 fragment 的方式由 OpenAPI 說明；後端預覽與接受一律從 body 讀取 token。`POST /invitations/preview` 是純讀取：檢查邀請、非本人與 Coach 資格，回傳 Coach 最少身分、期限與該邀請版本的同意內容，不消耗邀請。

接受流程由 `AcceptInvitationUseCase` 協調 coaching 與 user：

```mermaid
sequenceDiagram
    participant T as Trainee
    participant EP as Endpoint
    participant UC as AcceptInvitationUseCase
    participant IS as CoachingInvitationService
    participant RS as CoachingRelationshipService
    participant UR as UserRepository
    participant DB as PostgreSQL

    T->>EP: POST invitations/accept，token 與 consent_version
    EP->>EP: CurrentUser 與 token rate limit
    EP->>UC: execute
    UC->>UC: 非 admin 先檢查 FITNESS_COACHING 維護狀態
    UC->>IS: get_for_use，for_update=True
    IS->>DB: 依 token_hash 取邀請，FOR UPDATE 並重讀
    alt 同一 Trainee 重送已成功的接受
        UC->>DB: 依 participant 讀取原關係
        UC-->>EP: 原關係目前狀態，不重驗期限與 Coach 資格
    else 首次接受
        UC->>IS: ensure_pending、ensure_not_self、ensure_consent_current
        UC->>UR: get_module_eligibility，Coach 的 FITNESS_COACHING
        UR-->>UC: 帳號與 Module 資格
        UC->>RS: _create_uncommitted
        RS->>DB: 檢查有效組合；SAVEPOINT 內建立關係並 flush
        UC->>IS: _mark_accepted_uncommitted
        IS->>DB: 記錄接受者、accepted_at、relationship_id，flush
        UC->>DB: session.commit，唯一一次
        UC-->>EP: 關係詳情與對方最少身分
    end
    EP-->>T: ResponseSchema RelationshipDetailRead
```

- 未知、撤銷、到期、他人已接受的 token，以及 Coach 已失去資格，對外同為無效邀請的 404；接受自己的邀請拋 `BusinessError`。
- `consent_version` 必須符合該邀請保存的版本，不符回 409。
- 同一方向已有有效關係回 409，邀請不消耗；並行接受不同邀請時另由 `uq_coaching_relationships_active_pair` 保護，衝突轉為 409。
- 同一人重送可回已解除的原關係，沒有復活或建立新關係；重送仍先經登入、限流與維護檢查。
- 撤銷邀請會鎖本人邀請列；重複撤銷冪等，已接受則回 409，須改為解除關係。

## 2. 邀請狀態與關係生命週期

Coaching Invitation 沒有持久化的 `status` 欄位，Service 與 Repository 依相同優先序推導；到期不需要排程寫入：

```mermaid
flowchart TD
    A[讀取邀請欄位] --> B{accepted_at 有值？}
    B -- 是 --> C[accepted]
    B -- 否 --> D{revoked_at 有值？}
    D -- 是 --> E[revoked]
    D -- 否 --> F{expires_at 不晚於 now_utc？}
    F -- 是 --> G[expired]
    F -- 否 --> H[pending]
```

Coaching Relationship 則由 `ended_at` 判斷有效性；任一當事人呼叫 `POST /relationships/{relationship_id}/end`，`CoachingRelationshipService.end` 鎖列後寫入首次解除時間與解除者並 commit。重複解除不改寫首次資訊。

```mermaid
stateDiagram-v2
    [*] --> Active: 接受新邀請與同意，建立新列
    Active --> Ended: Coach 或 Trainee 明確解除
    Ended --> Ended: 重送 end，保留首次解除資訊
```

`Active`／`Ended` 是圖示名稱，資料庫沒有此狀態欄位。Module 撤銷不寫入關係；`Ended` 沒有回到 `Active` 的路徑。重新綁定須新邀請與同意，建立另一列。

關係列表／詳情是純讀取；`CoachingRelationshipQueryUseCase` 先取得本人參與的關係，再批次載入對方最少身分，不附訓練資料。

## 3. 模板、週期計畫與特別安排的寫入

Training Template 屬於 Coach 自己的模板庫；Training Program 與 Training Override 屬於某段有效關係。模板內容複製到後兩者時形成各自的 Set target 快照，不保留對模板的引用。

```mermaid
sequenceDiagram
    participant C as Coach
    participant UC as TrainingProgramWriteUseCase
    participant TR as TrainingTemplateRepository
    participant ER as ExerciseRepository
    participant PS as TrainingProgramService
    participant DB as PostgreSQL

    C->>UC: PUT 或 PATCH relationships/id/program
    UC->>TR: 批次讀取本人 from_template_id
    UC->>UC: 解析各星期的直接內容或模板快照
    UC->>ER: 一次驗證全部動作為存活的 Public Exercise
    UC->>PS: _replace_uncommitted 或 _patch_uncommitted
    PS->>DB: 鎖有效且 Coach-owned 的關係列
    PS->>DB: 讀取目前計畫，FOR UPDATE
    alt PUT 整份取代
        PS->>DB: 舊計畫軟刪除並 flush，建立新計畫
    else PATCH 指定星期
        PS->>PS: 比對 expected_version，不符回 409
        PS->>DB: 替換指定星期，空內容刪除該日列
    end
    PS-->>UC: ORM 計畫，尚未 commit
    UC->>DB: session.commit，唯一一次
    UC->>ER: 批次載入動作顯示資料
    UC-->>C: ProgramRead
```

- Training Template 的建立／修改走 `TrainingTemplateWriteUseCase`：先批次驗動作，呼叫 Service 的 uncommitted 路徑，再 commit 一次。PATCH 鎖本人模板並比對 `expected_version`；有帶 `sets` 就全量替換。
- Training Program 採 ISO 星期 1～7，缺少星期列代表休息，可只保存文字。PUT 取代整份，PATCH 只替換列出的星期；取代時版本沿用舊計畫加一。每段關係最多一份未刪除計畫。
- Training Override 建立時可直接給內容、複製本人模板，或複製目前計畫的某星期；三者擇一。建立與改日期接受今天或未來的臺北曆日，已過期的安排不可修改，但可刪除。
- Training Override 每段關係每日期最多一筆未刪除列；日期衝突回 409。更新沒有 `expected_version`，依鎖列後的寫入順序決定內容。
- 鎖序：計畫寫入／刪除及特別安排建立先鎖關係，與 `end` 共用；特別安排更新／刪除只鎖符合有效 Coach-owned 關係的安排列，這個差異見 ADR-0011。
- 三種內容都軟刪除；直接刪除由對應 Service commit。讀取則由 Service 列表或 `TrainingContentQueryUseCase` 組裝 DTO，不 commit。

## 4. 學員查某日／某週的 Today's training

`GET /v1/coaching/my-training` 由 `GetMyTrainingUseCase` 處理。`date` 與 `week_of` 擇一；都不帶取 `today_tpe()`，週查詢展開為週一到週日。

先列出本人作為 Trainee 的有效關係，再依關係 ID 批次載入計畫與指定日期的特別安排；每段關係、每天各自解析：

```mermaid
flowchart TD
    A[有效 Coaching Relationship 與目標日期] --> B{該日有 Training Override？}
    B -- 是 --> C[source=override，整天採用特別安排]
    B -- 否 --> D{有 Training Program？}
    D -- 否 --> E[source=none，空內容]
    D -- 是 --> F{該 ISO 星期有內容列？}
    F -- 是 --> G[source=program，採用該星期內容]
    F -- 否 --> H[source=program，空內容代表休息]
    C --> I[批次載入動作顯示資料與 Coach 最少身分]
    E --> I
    G --> I
    H --> I
    I --> J[回傳 days，各日 entries 依有效關係列出]
```

此流程只要求 Trainee 的 `WORKOUT_LOG`；不查 Coach 的 Module 資格，也沒有寫入副作用。動作已刪除時保留內容並標示 `exercise_available=false`。

## 5. 取得 Workout draft 與保存本人 Workout Log

`GET /v1/coaching/my-training/workout-draft` 指定 `relationship_id`，`GetWorkoutDraftUseCase` 只接受本人有效 Trainee 關係。預設按日期套用第 4 節的規則；提供 `program_weekday` 時直接讀週期計畫該星期，忽略 Training Override。

```mermaid
sequenceDiagram
    participant T as Trainee
    participant D as GetWorkoutDraftUseCase
    participant E as 訓練編輯器
    participant W as WorkoutService
    participant DB as PostgreSQL

    T->>D: GET my-training/workout-draft
    D->>D: 載入本人有效關係並解析來源
    D->>D: 排除不可用動作，另外列 unavailable_exercises
    D-->>E: WorkoutDraftRead，僅回傳可編輯的預填內容
    T->>E: 調整實際組數與內容
    E->>W: POST /v1/workout-logs/，本人 client_uuid 與 sets
    W->>W: 既有 owner 與 client_uuid 冪等規則
    W->>DB: 建立場次，Public Exercise 依既有規則 Fork
    W->>DB: 建立組數並 commit 一次
    W-->>T: 本人 WorkoutSessionRead
```

兩次請求各自獨立。GET 不建立 Fork、不寫 Workout Log、不記錄來源或完成度；實際保存沿用 fitness 的既有入口。編輯器如何追加、是否帶入休息秒數與備註屬前端行為，本文未重新查核前端。

## 6. Coach 查閱 Trainee 的 Workout Log

`GET /v1/coaching/relationships/{relationship_id}/workout-logs` 與單筆詳情都由 `TraineeWorkoutLogUseCase` 授權。Trainee id 只取自關係列，不接受用戶端指定任意 owner。

```mermaid
sequenceDiagram
    participant C as Coach
    participant G as Endpoint 與 Module guard
    participant UC as TraineeWorkoutLogUseCase
    participant RR as CoachingRelationshipRepository
    participant UR as UserRepository
    participant WR as WorkoutSessionRepository

    C->>G: GET relationships/id/workout-logs
    G->>G: CurrentUser、FITNESS_COACHING 與 WORKOUT_LOG
    G->>UC: list_logs 或 get_log
    UC->>RR: get_active_for_coach，限本人 Coach 的有效關係
    RR-->>UC: 關係中的 trainee_user_id
    UC->>UR: get_module_eligibility，Trainee 的 WORKOUT_LOG
    UR-->>UC: Trainee 帳號與 Module 資格
    UC->>WR: 以 trainee_user_id 查列表或單筆
    UC-->>C: TraineeWorkoutSessionRead，含 title、note 與計算值
```

關係不存在、已解除或請求者不是該關係的 Coach 回 404；資格投影不存在也回 404，Trainee 資格不符則回 403。授權成功後可讀全部歷史，包含綁定前的紀錄，列表的 keyword／日期／total 都沿用同一 owner 範圍。此流程純讀取，不 commit。

## 觀察（非圖）

- Coach 資格在預覽／首次接受邀請時查詢；接受鎖邀請列，不鎖 Coach 的 User／Module 列。與撤銷 Module 交錯時關係仍可能成立，屬 known-design §78 接受的取捨，不新增待修項。
- 訓練內容快照與動作顯示資料分開：模板編輯不改已複製的內容，但 Public Exercise 刪除後可能失去圖片，並標示不可用；原因與重評條件見 known-design §79。
- `my-training` 與 `workout-draft` 共用 loader，一次最多讀前 100 段有效 Trainee 關係，依 `created_at`、`id` 升冪。這是單次解析上限，不是關係建立數量上限。
- Repository 只 flush，跨 feature 寫入由 root Use Case commit；同一 Session 的資料查詢依序 await，課表與動作資料採批次載入。

## 驗證入口與待確認

- 邀請、重送、解除與重新綁定：[test_coaching_api_integration.py](../../../tests/integration/api/test_coaching_api_integration.py)。
- 跨 Coach 隔離與 Module 守衛：[test_coaching_authorization_api_integration.py](../../../tests/integration/api/test_coaching_authorization_api_integration.py)。
- 快照、版本、整天取代、撤銷 Module 後的學員讀取及刪除動作預填：[test_coaching_training_api_integration.py](../../../tests/integration/api/test_coaching_training_api_integration.py)。
- 本輪只做靜態查讀與文件驗證，未執行上述測試、瀏覽器或雙帳號驗收；Coaching 的獨立 Session 並行驗證界線維持 known-design §59／§78／§79。
