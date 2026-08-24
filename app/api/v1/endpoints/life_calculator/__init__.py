from fastapi import APIRouter

from app.api.v1.endpoints.life_calculator import goals, people

life_calculator_router = APIRouter()
life_calculator_router.include_router(people.router, prefix="/life-calculator/people", tags=["Life Calculator"])
life_calculator_router.include_router(goals.router, prefix="/life-calculator/goals", tags=["Life Calculator"])


def register_routes(api_router: APIRouter) -> None:
    """掛載人生計算器相關路由（追蹤對象、目標清單）。"""
    api_router.include_router(life_calculator_router)
