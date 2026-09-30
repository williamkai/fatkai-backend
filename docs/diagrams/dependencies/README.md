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
    n_endpoints -->|3| n_features_other
    n_endpoints -->|48| n_features_schemas
    n_endpoints -->|8| n_root_use_cases
    n_features_models -->|3| n_features_other
    n_features_other -->|3| n_features_models
    n_features_other -->|5| n_features_repositories
    n_features_other -->|6| n_features_schemas
    n_features_other -->|2| n_features_services
    n_features_repositories -->|37| n_features_models
    n_features_repositories -->|2| n_features_other
    n_features_schemas -->|1| n_features_models
    n_features_schemas -->|21| n_features_other
    n_features_services -->|25| n_features_models
    n_features_services -->|32| n_features_other
    n_features_services -->|30| n_features_repositories
    n_features_services -->|37| n_features_schemas
    n_features_use_cases -->|8| n_features_models
    n_features_use_cases -->|1| n_features_other
    n_features_use_cases -->|9| n_features_repositories
    n_features_use_cases -->|19| n_features_schemas
    n_features_use_cases -->|12| n_features_services
    n_guards -->|1| n_features_services
    n_guards -->|3| n_providers
    n_providers -->|12| n_features_repositories
    n_providers -->|16| n_features_services
    n_providers -->|6| n_features_use_cases
    n_providers -->|6| n_root_use_cases
    n_root_use_cases -->|6| n_features_models
    n_root_use_cases -->|9| n_features_other
    n_root_use_cases -->|24| n_features_repositories
    n_root_use_cases -->|11| n_features_schemas
    n_root_use_cases -->|8| n_features_services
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
    auth -->|10| user
    chat -.->|3| user
    date_invite -->|1| file
    date_invite -.->|2| user
    finance -.->|5| user
    fitness -->|4| file
    fitness -.->|2| user
    health -.->|1| user
    image_transform -->|3| file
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
| auth | user | 10 | 0 |
| chat | user | 0 | 3 |
| date_invite | file | 1 | 1 |
| date_invite | user | 0 | 2 |
| finance | user | 0 | 5 |
| fitness | file | 4 | 1 |
| fitness | user | 0 | 2 |
| health | user | 0 | 1 |
| image_transform | file | 3 | 1 |
| image_transform | user | 0 | 1 |
| life_calculator | user | 0 | 2 |
| note | file | 1 | 2 |
| note | user | 0 | 1 |
| notification | user | 0 | 1 |
| nutrition | file | 4 | 1 |
| nutrition | user | 0 | 2 |

## 規則檢查結果

- ✅ Repository 內沒有 `.commit()` 呼叫

### 待檢視：feature 內 Use Case 跨 feature 協調（應放 app/use_cases/）（4 處）

- `app/features/fitness/use_cases/manage_public_exercise_image.py:5` → `app.features.file.models`
- `app/features/fitness/use_cases/manage_public_exercise_image.py:7` → `app.features.file.services`
- `app/features/nutrition/use_cases/manage_public_food_item_image.py:5` → `app.features.file.models`
- `app/features/nutrition/use_cases/manage_public_food_item_image.py:7` → `app.features.file.services`

