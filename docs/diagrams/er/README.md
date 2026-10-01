<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# 全專案 ER 總覽

只列表名與外鍵關係；欄位細節請看各 feature 頁面。

- [chat](./chat.md)（3 張表）
- [date_invite](./date_invite.md)（5 張表）
- [file](./file.md)（1 張表）
- [finance](./finance.md)（7 張表）
- [fitness](./fitness.md)（3 張表）
- [health](./health.md)（1 張表）
- [image_transform](./image_transform.md)（2 張表）
- [life_calculator](./life_calculator.md)（2 張表）
- [note](./note.md)（3 張表）
- [notification](./notification.md)（1 張表）
- [nutrition](./nutrition.md)（2 張表）
- [user](./user.md)（6 張表）

```mermaid
erDiagram
    body_metric_logs
    chat_messages
    chat_room_members
    chat_rooms
    comments
    date_invite_guests
    date_invite_locations
    date_invite_responses
    date_invites
    date_locations
    diet_logs
    exercises
    file_resources
    finance_accounts
    finance_budget_items
    finance_budgets
    finance_categories
    finance_credit_card_settings
    finance_goals
    finance_transactions
    food_items
    image_transform_jobs
    image_transform_styles
    life_calculator_people
    life_goals
    note_file_attachments
    notes
    push_subscriptions
    system_modules
    user_module_access
    user_profiles
    user_roles
    user_social_accounts
    users
    workout_sessions
    workout_sets
    body_metric_logs }o--|| users : "user_id"
    chat_messages }o--|| chat_rooms : "room_id"
    chat_messages }o--|| users : "user_id"
    chat_room_members }o--|| chat_rooms : "room_id"
    chat_room_members }o--|| users : "user_id"
    chat_rooms }o--|| users : "owner_id"
    comments }o--o| comments : "parent_comment_id"
    comments }o--|| notes : "note_id"
    comments }o--|| users : "user_id"
    date_invite_guests }o--|| date_invites : "invite_id"
    date_invite_locations }o--|| date_invites : "invite_id"
    date_invite_locations }o--|| date_locations : "location_id"
    date_invite_responses }o--o| date_invite_locations : "selected_location_id"
    date_invite_responses }o--|| date_invite_guests : "guest_id"
    date_invites }o--|| users : "host_user_id"
    date_locations }o--o| file_resources : "image_file_id"
    date_locations }o--|| users : "host_user_id"
    diet_logs }o--o| food_items : "food_item_id"
    diet_logs }o--|| users : "user_id"
    exercises }o--o| exercises : "parent_id"
    exercises }o--o| file_resources : "image_file_id"
    exercises }o--o| users : "creator_id"
    exercises }o--o| users : "last_editor_id"
    file_resources }o--|| users : "user_id"
    finance_accounts }o--o| finance_accounts : "parent_id"
    finance_accounts }o--|| users : "user_id"
    finance_budget_items }o--|| finance_budgets : "budget_id"
    finance_budget_items }o--|| finance_categories : "category_id"
    finance_budgets }o--|| users : "user_id"
    finance_categories }o--o| finance_categories : "parent_id"
    finance_categories }o--o| users : "user_id"
    finance_credit_card_settings |o--|| finance_accounts : "account_id"
    finance_credit_card_settings }o--o| finance_accounts : "default_payment_account_id"
    finance_goals }o--|| finance_accounts : "linked_account_id"
    finance_goals }o--|| users : "user_id"
    finance_transactions }o--o| finance_accounts : "transfer_account_id"
    finance_transactions }o--o| finance_categories : "category_id"
    finance_transactions }o--|| finance_accounts : "account_id"
    finance_transactions }o--|| users : "user_id"
    food_items }o--o| file_resources : "image_file_id"
    food_items }o--o| food_items : "parent_id"
    food_items }o--o| users : "creator_id"
    food_items }o--o| users : "last_editor_id"
    image_transform_jobs }o--o| file_resources : "result_file_id"
    image_transform_jobs }o--o| file_resources : "source_file_id"
    image_transform_jobs }o--o| image_transform_styles : "style_id"
    image_transform_jobs }o--|| users : "user_id"
    life_calculator_people }o--|| users : "user_id"
    life_goals }o--o| life_calculator_people : "person_id"
    life_goals }o--|| users : "user_id"
    note_file_attachments }o--|| file_resources : "file_resource_id"
    note_file_attachments }o--|| notes : "note_id"
    notes }o--|| users : "user_id"
    push_subscriptions }o--|| users : "user_id"
    user_module_access }o--|| system_modules : "module_id"
    user_module_access }o--|| users : "user_id"
    user_profiles |o--|| users : "user_id"
    user_social_accounts }o--|| users : "user_id"
    users }o--|| user_roles : "role_id"
    workout_sessions }o--|| users : "user_id"
    workout_sets }o--|| exercises : "exercise_id"
    workout_sets }o--|| workout_sessions : "session_id"
```
