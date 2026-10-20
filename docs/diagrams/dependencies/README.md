<!-- 此檔由 scripts/gen_dependency_diagrams.py 產生，請勿手動修改；重跑：make diagrams-deps -->
# 第 3 層：依賴關係圖與規則檢查

由 `ast` 分析 `app/` 內所有 import 產生。線上的數字是 import 語句數量，不是呼叫次數。

## 1. 業務分層之間的依賴

不含 core／database／shared／utils／docs，只看業務分層。

```mermaid
flowchart TB
    n_endpoints["Endpoint"]
    n_features_models["Model"]
    n_features_other["feature 其他"]
    n_features_repositories["Repository"]
    n_features_schemas["Schema"]
    n_features_services["Service"]
    n_features_use_cases["feature Use Case"]
    n_guards["guards"]
    n_providers["providers"]
    n_root_use_cases["app/use_cases"]
    n_endpoints -->|5| n_features_other
    n_endpoints -->|61| n_features_schemas
    n_endpoints -->|1| n_features_services
    n_endpoints -->|16| n_root_use_cases
    n_features_models -->|8| n_features_other
    n_features_other -->|3| n_features_models
    n_features_other -->|5| n_features_repositories
    n_features_other -->|7| n_features_schemas
    n_features_other -->|2| n_features_services
    n_features_repositories -->|44| n_features_models
    n_features_repositories -->|5| n_features_other
    n_features_schemas -->|1| n_features_models
    n_features_schemas -->|30| n_features_other
    n_features_services -->|34| n_features_models
    n_features_services -->|35| n_features_other
    n_features_services -->|37| n_features_repositories
    n_features_services -->|45| n_features_schemas
    n_features_use_cases -->|11| n_features_models
    n_features_use_cases -->|2| n_features_other
    n_features_use_cases -->|10| n_features_repositories
    n_features_use_cases -->|21| n_features_schemas
    n_features_use_cases -->|12| n_features_services
    n_guards -->|2| n_features_services
    n_guards -->|3| n_providers
    n_providers -->|13| n_features_repositories
    n_providers -->|17| n_features_services
    n_providers -->|6| n_features_use_cases
    n_providers -->|8| n_root_use_cases
    n_root_use_cases -->|14| n_features_models
    n_root_use_cases -->|18| n_features_other
    n_root_use_cases -->|52| n_features_repositories
    n_root_use_cases -->|19| n_features_schemas
    n_root_use_cases -->|18| n_features_services
```

## 2. Feature 之間的依賴

實線是執行期 import，虛線是只在 `TYPE_CHECKING` 內的型別引用。

```mermaid
flowchart LR
    auth
    chat
    date_invite
    file
    finance
    fitness
    health
    image_transform
    life_calculator
    note
    notification
    nutrition
    user
    auth -->|11| user
    chat -.->|3| user
    date_invite -->|1| file
    date_invite -.->|2| user
    finance -.->|5| user
    fitness -->|4| file
    fitness -.->|2| user
    health -.->|1| user
    image_transform -->|4| file
    image_transform -.->|1| user
    life_calculator -.->|2| user
    note -->|1| file
    note -.->|1| user
    notification -.->|1| user
    nutrition -->|4| file
    nutrition -.->|2| user
```

| 來源 feature | 目標 feature | 執行期 import | 僅型別（TYPE_CHECKING） |
|---|---|---|---|
| auth | user | 11 | 0 |
| chat | user | 0 | 3 |
| date_invite | file | 1 | 1 |
| date_invite | user | 0 | 2 |
| finance | user | 0 | 5 |
| fitness | file | 4 | 1 |
| fitness | user | 0 | 2 |
| health | user | 0 | 1 |
| image_transform | file | 4 | 1 |
| image_transform | user | 0 | 1 |
| life_calculator | user | 0 | 2 |
| note | file | 1 | 2 |
| note | user | 0 | 1 |
| notification | user | 0 | 1 |
| nutrition | file | 4 | 1 |
| nutrition | user | 0 | 2 |

## 規則檢查結果

等級：**違規**＝明確抵觸 `AGENTS.md`；**待檢視**＝可能合理，需人工判斷；**組裝層（預期）**＝`core/factory.py`、`core/bootstrap.py`、`core/setup/` 負責接線，依賴業務層屬預期，只列出不計入待檢視。

- ✅ Repository 內沒有 `.commit()` 呼叫

### 待檢視：core 依賴業務層（應改由組裝層注入，避免基礎層反向依賴）（3 處）

- `app/core/realtime/registry.py:7` → `app.features.chat.constants`
- `app/core/realtime/registry.py:8` → `app.features.chat.realtime_guard`
- `app/core/realtime/registry.py:9` → `app.features.note.constants`

### 待檢視：feature 內 Use Case 跨 feature 協調（應放 app/use_cases/）（4 處）

- `app/features/fitness/use_cases/manage_public_exercise_image.py:5` → `app.features.file.models`
- `app/features/fitness/use_cases/manage_public_exercise_image.py:7` → `app.features.file.services`
- `app/features/nutrition/use_cases/manage_public_food_item_image.py:5` → `app.features.file.models`
- `app/features/nutrition/use_cases/manage_public_food_item_image.py:7` → `app.features.file.services`

### 組裝層（預期）：core 組裝層依賴業務層（負責接線，預期內）（4 處）

- `app/core/bootstrap.py:13` → `app.features.user.services.module_availability_service`
- `app/core/factory.py:3` → `app.api.v1.api`
- `app/core/factory.py:4` → `app.api.v1.docs.base_doc`
- `app/core/setup/lifespan.py:13` → `app.features.image_transform.result_consumer`

