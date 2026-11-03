from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin,
    auth,
    chat,
    coaching,
    date_invite,
    file,
    finance,
    fitness,
    health,
    image_transform,
    insights,
    life_calculator,
    note,
    notification,
    nutrition,
    options,
    restaurant,
    sync_status,
    user,
)

api_router = APIRouter()


# ─────────────────────────────────────────────────────────────────────────────
# API v1 路由彙總
# 掛載契約（新增路由時擇一）：
#   子目錄 domain → <domain>.register_routes(api_router)（prefix/tags 在 domain __init__.py）
#   根目錄單檔   → api_router.include_router(<mod>.router, prefix="...", tags=[...])
# Tags 影響 Swagger UI 分組；domain 內子 router 的 tags 在各自 __init__.py 設定
# ─────────────────────────────────────────────────────────────────────────────

# ── 平台 ── /auth、/users、/admin

api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(user.router, prefix="/users", tags=["Users"])
admin.register_routes(api_router)

# ── 營養 Nutrition ── /food-items、/diet-logs、/food-recommendations

nutrition.register_routes(api_router)

# ── 健身 Fitness ── /exercises、/workout-logs

fitness.register_routes(api_router)

# ── 健康 Health ── /body-metrics；insights 為跨飲食＋體重聚合

health.register_routes(api_router)
api_router.include_router(insights.router, prefix="/insights", tags=["Insights"])

# ── 筆記 Note ── /notes、/notes/public

note.register_routes(api_router)

# ── 人生計算器 Life Calculator ── /life-calculator/people、/life-calculator/goals

life_calculator.register_routes(api_router)

# ── 記帳 Finance ── /finance/*

finance.register_routes(api_router)

# ── 聊天室 Chat ── /chat/rooms

chat.register_routes(api_router)

# ── 教練指導 Coaching ── /coaching/invitations、/coaching/relationships（學員端只需登入）

coaching.register_routes(api_router)

# ── 約會邀請 Date Invite ── /date-invites/*、/date-invites/guest/*（token 以 X-Guest-Token header 傳入）

date_invite.register_routes(api_router)

# ── 圖片轉換 Image Transform ── /image-transforms（背景 worker 非同步處理）

api_router.include_router(image_transform.router, prefix="/image-transforms", tags=["Image Transform"])

# ── 推播通知 Notification ── /notifications/subscriptions

notification.register_routes(api_router)

# ── 餐廳點餐 Restaurant ── /restaurant/sessions（顧客端只需登入；後臺在 /admin/restaurant）

restaurant.register_routes(api_router)

# ── 基礎設施 ── /options、/files

api_router.include_router(options.router, prefix="/options", tags=["Options"])
api_router.include_router(file.router, prefix="/files", tags=["Files"])
api_router.include_router(sync_status.router, prefix="/sync", tags=["Sync"])
