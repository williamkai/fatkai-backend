# Project Context（跨 Repo 全局說明）

## 專案概覽
全端健身/飲食管理應用。
- 後端：FastAPI（獨立 repo）
- 前端：Vue 3 + TypeScript（獨立 repo）

## 前後端溝通契約

### API 基礎
- 所有 API 呼叫經由前端 `src/core/request.ts` 統一處理
- 錯誤處理統一在 `src/core/handlingErrors.ts`

### Schema ↔ Types 對應關係
| 後端 Pydantic Schema | 前端 Types |
|---|---|
| `app/schemas/auth_schema.py` | `src/features/auth/types/index.ts` |
| `app/schemas/user_schema.py` | `src/features/user/types/index.ts` |
| `app/schemas/admin_schema.py` | `src/features/admin/types/` |
| `app/schemas/body_metric_schema.py` | `src/features/` *(待補)* |
| `app/schemas/diet_log_schema.py` | `src/features/diet-log/types/index.ts` |
| `app/schemas/exercise_schema.py` | `src/features/exercise-library/types/index.ts` |
| `app/schemas/food_item_schema.py` | `src/features/food-library/types/index.ts` |
| `app/schemas/note_schema.py` | `src/features/note/types/index.ts` |
| `app/schemas/workout_schema.py` | `src/features/workout-log/types/index.ts` |
| `app/schemas/file_schema.py` | `src/features/file/api/index.ts` |

## 跨 Repo 高風險連鎖點
改動以下任一項，**兩個 repo 都需要同步確認**：

1. 後端 `app/schemas/` 欄位新增/修改/刪除
   → 前端對應 `types/index.ts` 必須同步更新

2. 後端 API response 結構調整
   → 前端對應 `features/<feature>/api/index.ts` 需確認解析邏輯

3. 後端新增/移除 API endpoint
   → 前端 `features/<feature>/api/index.ts` 需新增或移除對應呼叫

4. 後端認證邏輯變更（`app/core/security.py`、`app/api/dependencies/auth.py`）
   → 前端 `src/stores/auth.ts` 與路由守衛需確認是否受影響
