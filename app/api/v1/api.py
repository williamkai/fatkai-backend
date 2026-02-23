from fastapi import APIRouter

# 引入你的 Endpoints
# 💡 [Template Note]: 當你新增一個功能模組 (如 User)，請在這裡匯入
from app.api.v1.endpoints import admin, auth, diet_log, exercise, food_item, user, workout

# 建立一個總管 Router
api_router = APIRouter()


# --- 路由註冊區 ---
# 格式: api_router.include_router(模組.router, prefix="網址前綴", tags=["Swagger分類"])
# 💡 [Template Note]: Tags 會影響 Swagger UI 的分組顯示
# 未來範例:
# api_router.include_router(user.router, prefix="/users", tags=["Users"])

api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(user.router, prefix="/users", tags=["Users"]) # 👈 確保這行存在
api_router.include_router(food_item.router, prefix="/food-items", tags=["FoodItems"]) # 👈 新增註冊
api_router.include_router(admin.router, prefix="/admin", tags=["Admin"])
api_router.include_router(diet_log.router, prefix="/diet-logs", tags=["DietLogs"])
api_router.include_router(exercise.router, prefix="/exercises", tags=["Exercises"])
api_router.include_router(workout.router, prefix="/workout-logs", tags=["WorkoutLogs"])
