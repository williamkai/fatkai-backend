from fastapi import APIRouter

from app.schemas.response import ResponseSchema
from app.schemas.user_schema import UserCreate, UserRead
from app.api.dependencies.services import UserServiceDep
from app.api.v1.docs import user_doc


router = APIRouter()

@router.post(
    "/",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.REGISTER_SUMMARY,
    description=user_doc.REGISTER_DESC,
    responses=user_doc.REGISTER_RESPONSES,
)
async def register(
    user_in: UserCreate,
    service: UserServiceDep
):
    new_user = await service.register_user(user_in)
    return ResponseSchema(data=new_user)