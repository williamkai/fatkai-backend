# app/api/v1/endpoints/user.py
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import get_user_service
from app.schemas.response import ResponseSchema
from app.schemas.user_schema import UserCreate, UserRead
from app.services.user_service import UserService

router = APIRouter()


@router.post(
    "/",
    response_model=ResponseSchema[UserRead],
    summary="[一般] 使用者註冊",
    description="""
    ## 功能說明
    開放給外部使用者的註冊接口。註冊成功後，帳號預設為啟用狀態，並賦予 `user` (一般會員) 權限。

    ## 限制條件
    1. **Username**: 必須唯一。
    2. **Email**: 必須唯一且符合格式。

    ## 錯誤代碼說明
    - **409 Conflict**: 使用者名稱或 Email 已經被註冊。
    - **500 Internal Server Error**: 系統缺少預設角色設定 (請聯繫管理員)。
    """,
    responses={
        409: {
            "description": "資源衝突 (Conflict)",
            "content": {
                "application/json": {
                    "example": {"code": 409, "message": "此 Email 已經被註冊", "data": None}
                }
            },
        },
        500: {
            "description": "系統錯誤",
            "content": {
                "application/json": {
                    "example": {"code": 500, "message": "系統錯誤：找不到預設角色設定", "data": None}
                }
            }
        },
    },
)
async def register(
        user_in: UserCreate,
        service: Annotated[UserService, Depends(get_user_service)]
):
    """
    (此 Docstring 會被 summary 和 description 覆蓋，保留給 IDE 看)
    一般使用者註冊接口
    """
    new_user = await service.register_user(user_in)
    return ResponseSchema(data=new_user)
