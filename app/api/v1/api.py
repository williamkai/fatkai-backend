from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    body_metric,
    diet_log,
    exercise,
    file,
    food_item,
    insights,
    note,
    note_public,
    options,
    user,
    workout,
)
from app.api.v1.endpoints.admin import admin_router
from app.api.v1.endpoints.finance import router as finance_router

api_router = APIRouter()


# --- 路由註冊區 ---
# 格式: api_router.include_router(模組.router, prefix="網址前綴", tags=["Swagger分類"])
# 💡 [Template Note]: Tags 會影響 Swagger UI 的分組顯示
# 未來範例:
# api_router.include_router(user.router, prefix="/users", tags=["Users"])

# --- 核心模組 ---
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(user.router, prefix="/users", tags=["Users"])
api_router.include_router(admin_router, prefix="/admin")

# --- 業務模組 (健康/生活) ---
api_router.include_router(food_item.router, prefix="/food-items", tags=["FoodItems"])
api_router.include_router(diet_log.router, prefix="/diet-logs", tags=["DietLogs"])
api_router.include_router(exercise.router, prefix="/exercises", tags=["Exercises"])
api_router.include_router(workout.router, prefix="/workout-logs", tags=["WorkoutLogs"])
api_router.include_router(body_metric.router, prefix="/body-metrics", tags=["BodyMetrics"])
api_router.include_router(insights.router, prefix="/insights", tags=["Insights"])
api_router.include_router(note.router, prefix="/notes", tags=["Notes"])
api_router.include_router(note_public.router, prefix="/notes/public", tags=["Notes (Public)"])

# --- 記帳模組 (Finance) ---
api_router.include_router(finance_router, prefix="/finance")

# --- 工具模組 ---
api_router.include_router(options.router, prefix="/options", tags=["Options"])
api_router.include_router(file.router, prefix="/files", tags=["Files"])
