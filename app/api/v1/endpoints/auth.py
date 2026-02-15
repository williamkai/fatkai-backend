# app/api/v1/endpoints/auth.py
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, get_auth_service
from app.schemas.auth_schema import LoginRequest, Token
from app.schemas.response import ResponseSchema
from app.schemas.user_schema import UserRead
from app.services.auth_service import AuthService

router = APIRouter()


@router.post(
    "/login",
    response_model=ResponseSchema[Token],
    summary="[公開] 使用者登入",
    description="""
    ## 功能說明
    使用帳號 (Username) 與密碼 (Password) 獲取 JWT 存取憑證。

    ## 回傳內容
    - **access_token**: 用於後續 API 請求的 Bearer Token (短效期)。
    - **refresh_token**: 用於刷新 Access Token (長效期)。
    """,
    responses={
        401: {
            "description": "認證失敗",
            "content": {
                "application/json": {
                    "example": {"code": 401, "message": "帳號或密碼錯誤", "data": None}
                }
            },
        },
        422: {
            "description": "資料格式錯誤 (Validation Error)",
        },
    },
)
async def login(
        data: LoginRequest,
        service: Annotated[AuthService, Depends(get_auth_service)]
):
    """
    登入並取得 Access Token
    """
    token_data = await service.login(data)
    return ResponseSchema(data=token_data)


@router.get(
    "/me",
    response_model=ResponseSchema[UserRead],
    summary="[權限] 取得當前用戶資訊",
    description="""
    ## 功能說明
    解析 Header 中的 Bearer Token，回傳該 Token 所屬的使用者詳細資料。

    ## 權限要求
    - 需要在 Header 帶入 `Authorization: Bearer <your_token>`
    """,
    responses={
        401: {
            "description": "憑證無效或已過期",
            "content": {
                "application/json": {
                    "example": {"code": 401, "message": "憑證已過期，請重新登入", "data": None}
                }
            },
        },
        403: {
            "description": "權限不足 (或帳號被停用)",
            "content": {
                "application/json": {
                    "example": {"code": 403, "message": "帳號已被停用", "data": None}
                }
            },
        }
    },
)
async def get_me(
        current_user: CurrentUser
):
    """
    取得登入者的詳細資料
    """
    return ResponseSchema(data=current_user)
