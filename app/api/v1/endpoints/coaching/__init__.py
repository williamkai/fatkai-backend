from fastapi import APIRouter

from app.api.v1.endpoints.coaching import (
    invitations,
    my_training,
    overrides,
    programs,
    relationships,
    templates,
    trainee_workout_logs,
)

# ─────────────────────────────────────────────────────────────────────────────
# Coaching Router 組裝
# 刻意不在 router 層掛 require_module：學員端只需登入（my-training 另需 WORKOUT_LOG）；
# 教練端守衛逐路由宣告，見各檔案
# ─────────────────────────────────────────────────────────────────────────────

coaching_router = APIRouter()
coaching_router.include_router(invitations.router, prefix="/invitations", tags=["Coaching - Invitations"])
coaching_router.include_router(relationships.router, prefix="/relationships", tags=["Coaching - Relationships"])
coaching_router.include_router(
    trainee_workout_logs.router, prefix="/relationships", tags=["Coaching - Trainee Workout Logs"]
)
coaching_router.include_router(templates.router, prefix="/templates", tags=["Coaching - Templates"])
coaching_router.include_router(programs.router, prefix="/relationships", tags=["Coaching - Programs"])
coaching_router.include_router(overrides.relationship_router, prefix="/relationships", tags=["Coaching - Overrides"])
coaching_router.include_router(overrides.router, prefix="/overrides", tags=["Coaching - Overrides"])
coaching_router.include_router(my_training.router, prefix="/my-training", tags=["Coaching - My Training"])


def register_routes(api_router: APIRouter) -> None:
    """掛載教練指導路由。"""
    api_router.include_router(coaching_router, prefix="/coaching")
