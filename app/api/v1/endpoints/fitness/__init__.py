from fastapi import APIRouter

from app.api.v1.endpoints.fitness import exercise, workout

fitness_router = APIRouter()
fitness_router.include_router(exercise.router, prefix="/exercises", tags=["Exercises"])
fitness_router.include_router(workout.router, prefix="/workout-logs", tags=["WorkoutLogs"])


def register_routes(api_router: APIRouter) -> None:
    """掛載健身相關路由（動作庫、訓練紀錄）。"""
    api_router.include_router(fitness_router)
