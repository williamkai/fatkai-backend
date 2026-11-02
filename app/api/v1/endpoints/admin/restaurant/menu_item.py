from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentSuperUser, ManageMenuItemImageUseCaseDep, MenuItemServiceDep
from app.api.v1.docs.admin.restaurant import menu_item as menu_item_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.features.restaurant.schemas.menu_item_schema import (
    AdminMenuItemListParams,
    MenuItemCreate,
    MenuItemRead,
    MenuItemUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[MenuItemRead],
    summary=menu_item_doc.LIST_SUMMARY,
    description=menu_item_doc.LIST_DESC,
    responses=menu_item_doc.LIST_RESPONSES,
)
async def list_menu_items(
    service: MenuItemServiceDep,
    params: AdminMenuItemListParams = Depends(),
) -> PageResponseSchema[MenuItemRead]:
    result = await service.list_menu_items_for_admin(params)
    return PageResponseSchema[MenuItemRead](data=result)


@router.get(
    "/{menu_item_id}",
    response_model=ResponseSchema[MenuItemRead],
    summary=menu_item_doc.GET_SUMMARY,
    description=menu_item_doc.GET_DESC,
    responses=menu_item_doc.GET_RESPONSES,
)
async def get_menu_item(menu_item_id: int, service: MenuItemServiceDep) -> ResponseSchema[MenuItemRead]:
    result = await service.get_menu_item(menu_item_id)
    return ResponseSchema[MenuItemRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[MenuItemRead],
    summary=menu_item_doc.CREATE_SUMMARY,
    description=menu_item_doc.CREATE_DESC,
    responses=menu_item_doc.CREATE_RESPONSES,
)
async def create_menu_item(obj_in: MenuItemCreate, service: MenuItemServiceDep) -> ResponseSchema[MenuItemRead]:
    result = await service.create_menu_item(obj_in)
    return ResponseSchema[MenuItemRead](data=result)


@router.patch(
    "/{menu_item_id}",
    response_model=ResponseSchema[MenuItemRead],
    summary=menu_item_doc.PATCH_SUMMARY,
    description=menu_item_doc.PATCH_DESC,
    responses=menu_item_doc.PATCH_RESPONSES,
)
async def update_menu_item(
    menu_item_id: int, obj_in: MenuItemUpdate, service: MenuItemServiceDep
) -> ResponseSchema[MenuItemRead]:
    result = await service.update_menu_item(menu_item_id, obj_in)
    return ResponseSchema[MenuItemRead](data=result)


@router.patch(
    "/{menu_item_id}/image",
    response_model=ResponseSchema[FileUploadResponse],
    summary=menu_item_doc.PATCH_IMAGE_SUMMARY,
    description=menu_item_doc.PATCH_IMAGE_DESC,
    responses=menu_item_doc.PATCH_IMAGE_RESPONSES,
)
async def patch_menu_item_image(
    menu_item_id: int,
    use_case: ManageMenuItemImageUseCaseDep,
    current_user: CurrentSuperUser,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    image = await use_case.patch_image(menu_item_id=menu_item_id, actor_user_id=current_user.user_id, file=data.file)
    return ResponseSchema[FileUploadResponse](data=image)


@router.delete(
    "/{menu_item_id}",
    response_model=ResponseSchema[bool],
    summary=menu_item_doc.DELETE_SUMMARY,
    description=menu_item_doc.DELETE_DESC,
    responses=menu_item_doc.DELETE_RESPONSES,
)
async def delete_menu_item(menu_item_id: int, service: MenuItemServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_menu_item(menu_item_id)
    return ResponseSchema[bool](data=result)
