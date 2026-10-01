from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.core.exceptions import DatabaseError
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_FOOD_ITEMS = "/v1/food-items"
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    return tmp_path


def _food_payload(name: str) -> dict[str, object]:
    return {
        "name": name,
        "brand": "Fatkai",
        "serving_amount": 100,
        "serving_unit": "g",
        "total_servings": 1,
        "calories": 165,
        "protein": 31,
        "fat": 3.6,
        "carbohydrates": 0,
    }


async def test_patch_food_image_given_public_root_by_ordinary_user_will_auto_sync_empty_forks(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """一般使用者（非 Admin，只要開通 FOOD_LIB + FILES）可以直接維護 Public 根項目的
    代表圖片，且同一次請求會自動把圖片指派給仍為空白的既有 Fork，不需要再呼叫額外的同步端點。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=owner_headers, json=_food_payload("一般使用者上傳雞胸肉"))
    )
    # 建立即分支：POST 回傳的是自己的私人 fork，parent_id 才是公開根項目。
    public_id = cast(int, created["parent_id"])
    own_fork_id = cast(int, created["id"])

    other_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG})
    log = _object_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=other_headers,
            json={"food_item_id": public_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )
    other_fork_id = cast(int, log["food_item_id"])

    response = await async_client.patch(
        f"{_FOOD_ITEMS}/{public_id}/image",
        headers=owner_headers,
        files={"file": ("food.png", _MINIMAL_PNG, "image/png")},
    )

    image = _object_data(response)
    assert image["filename"] == "food.png"
    public_detail = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{public_id}", headers=owner_headers))
    assert public_detail["image_url"] == image["url"]

    own_fork = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{own_fork_id}", headers=owner_headers))
    assert own_fork["image_url"] == image["url"]
    other_fork = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{other_fork_id}", headers=other_headers))
    assert other_fork["image_url"] == image["url"]


async def test_patch_food_image_given_shared_image_replaced_will_advance_sync_cursor_for_root_and_forks(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """L-070：原地替換共享 FileResource 後，引用它的 root 與 Fork 都要出現在舊 cursor 的同步並帶新 image_url。"""
    headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=headers, json=_food_payload("替換圖片同步雞胸"))
    )
    public_id, fork_id = cast(int, created["parent_id"]), cast(int, created["id"])
    first = _object_data(
        await async_client.patch(
            f"{_FOOD_ITEMS}/{public_id}/image", headers=headers, files={"file": ("a.png", _MINIMAL_PNG, "image/png")}
        )
    )
    synced = _object_data(await async_client.get(f"{_FOOD_ITEMS}/sync", headers=headers))
    cursor = max(item["updated_at"] for item in synced["items"])

    second = _object_data(
        await async_client.patch(
            f"{_FOOD_ITEMS}/{public_id}/image", headers=headers, files={"file": ("b.png", _MINIMAL_PNG, "image/png")}
        )
    )
    after = _object_data(await async_client.get(f"{_FOOD_ITEMS}/sync", headers=headers, params={"since": cursor}))

    assert second["url"] != first["url"]
    items = {item["id"]: item for item in after["items"]}
    assert {public_id, fork_id} <= set(items)
    assert items[public_id]["image_url"] == items[fork_id]["image_url"] == second["url"]


async def test_patch_food_image_given_own_fork_will_point_to_new_file_without_touching_shared_resource(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """換自己 Fork 的圖片，只改這筆的指向，不動公開根與其他人仍在共用的那個共享 FileResource。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=owner_headers, json=_food_payload("一般使用者自訂圖地瓜"))
    )
    public_id = cast(int, created["parent_id"])
    own_fork_id = cast(int, created["id"])

    # 先讓公開根有圖，這次上傳因為 fork 圖片仍是空的，會自動同步，讓 fork 一開始與公開根共用同一個 FileResource。
    shared_image = _object_data(
        await async_client.patch(
            f"{_FOOD_ITEMS}/{public_id}/image",
            headers=owner_headers,
            files={"file": ("shared.png", _MINIMAL_PNG, "image/png")},
        )
    )
    fork_before = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{own_fork_id}", headers=owner_headers))
    assert fork_before["image_url"] == shared_image["url"]

    own_image = _object_data(
        await async_client.patch(
            f"{_FOOD_ITEMS}/{own_fork_id}/image",
            headers=owner_headers,
            files={"file": ("own.png", _MINIMAL_PNG, "image/png")},
        )
    )

    assert own_image["id"] != shared_image["id"]
    fork_after = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{own_fork_id}", headers=owner_headers))
    assert fork_after["image_url"] == own_image["url"]
    public_after = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{public_id}", headers=owner_headers))
    assert public_after["image_url"] == shared_image["url"]
    # 舊的共享檔案不能被刪除：公開根還在用。
    assert (upload_dir / cast(str, shared_image["url"]).rsplit("/", 1)[-1]).exists()
    assert (upload_dir / cast(str, own_image["url"]).rsplit("/", 1)[-1]).exists()


async def test_patch_food_image_given_others_fork_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=owner_headers, json=_food_payload("別人的分支燕麥"))
    )
    own_fork_id = cast(int, created["id"])

    intruder_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    response = await async_client.patch(
        f"{_FOOD_ITEMS}/{own_fork_id}/image",
        headers=intruder_headers,
        files={"file": ("forbidden.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 403
    assert response.json()["message"] == "只能管理自己 Fork 的代表圖片"
    assert not any(upload_dir.iterdir())


async def test_patch_food_image_given_others_fork_by_admin_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """L-040：Fork 圖片只有 creator 能改，Admin 也回 403，不寫入檔案且 Fork 圖片不變（known-design §35）。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=owner_headers, json=_food_payload("待審核分支優格"))
    )
    own_fork_id = cast(int, created["id"])

    admin_headers = await _admin_headers(async_client)
    response = await async_client.patch(
        f"{_FOOD_ITEMS}/{own_fork_id}/image",
        headers=admin_headers,
        files={"file": ("moderated.png", _MINIMAL_PNG, "image/png")},
    )

    fork = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{own_fork_id}", headers=owner_headers))
    assert response.status_code == 403
    assert response.json()["message"] == "只能管理自己 Fork 的代表圖片"
    assert fork["image_url"] is None
    assert not any(upload_dir.iterdir())


async def test_patch_food_image_given_sync_forks_failure_will_not_leave_orphan_file(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回歸測試：換公開根圖片時，若同步空 Fork 那一步失敗（DB 錯誤／連線斷開），已經寫入磁碟
    的新檔案必須被清理，不能留下永遠沒有 DB row 指認、purge_orphans 也掃不到的孤兒檔案。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=owner_headers, json=_food_payload("同步失敗回歸測試優格"))
    )
    public_id = cast(int, created["parent_id"])

    async def _boom(*args: object, **kwargs: object) -> int:
        raise DatabaseError(message="simulated sync-forks failure")

    monkeypatch.setattr(
        "app.features.nutrition.repositories.food_item_repo.FoodItemRepository.assign_image_to_empty_forks",
        _boom,
    )

    response = await async_client.patch(
        f"{_FOOD_ITEMS}/{public_id}/image",
        headers=owner_headers,
        files={"file": ("food.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 500
    assert not any(upload_dir.iterdir())


async def test_patch_food_image_given_user_without_files_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=owner_headers, json=_food_payload("沒有檔案模組花椰菜"))
    )
    public_id = cast(int, created["parent_id"])

    no_files_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB})
    response = await async_client.patch(
        f"{_FOOD_ITEMS}/{public_id}/image",
        headers=no_files_headers,
        files={"file": ("forbidden.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 403
    assert not any(upload_dir.iterdir())


async def test_food_item_authorization_matrix_given_foreign_fork_admin_root_and_module_gaps_will_enforce_boundaries(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """R-055：他人 Private Fork 的 GET／DELETE 拒絕且資料不變；一般 User 不能 sync-forks；
    有 FILES 缺 FOOD_LIB 的圖片 PATCH 也拒絕；Admin 可刪除他人建立的 Public root。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(_FOOD_ITEMS + "/", headers=owner_headers, json=_food_payload("授權矩陣燕麥"))
    )
    fork_id, root_id = cast(int, created["id"]), cast(int, created["parent_id"])
    intruder_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FOOD_LIB, ModuleCode.FILES})
    files_only_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FILES})

    foreign_read = await async_client.get(f"{_FOOD_ITEMS}/{fork_id}", headers=intruder_headers)
    foreign_delete = await async_client.delete(f"{_FOOD_ITEMS}/{fork_id}", headers=intruder_headers)
    sync_forks = await async_client.post(f"/v1/admin/food-items/{root_id}/image/sync-forks", headers=intruder_headers)
    no_food_lib = await async_client.patch(
        f"{_FOOD_ITEMS}/{root_id}/image",
        headers=files_only_headers,
        files={"file": ("forbidden.png", _MINIMAL_PNG, "image/png")},
    )

    statuses = [foreign_read, foreign_delete, sync_forks, no_food_lib]
    assert [response.status_code for response in statuses] == [403, 403, 403, 403]
    assert not any(upload_dir.iterdir())
    assert _object_data(await async_client.get(f"{_FOOD_ITEMS}/{fork_id}", headers=owner_headers))["id"] == fork_id

    admin_delete = await async_client.delete(f"{_FOOD_ITEMS}/{root_id}", headers=await _admin_headers(async_client))
    assert admin_delete.status_code == 200
    assert (await async_client.get(f"{_FOOD_ITEMS}/{root_id}", headers=owner_headers)).status_code == 404


async def _user_headers(
    client: AsyncClient,
    api_user_factory: ApiUserFactory,
    module_codes: set[ModuleCode],
) -> dict[str, str]:
    credentials = await api_user_factory.create(module_codes=frozenset(module_codes))
    token = await async_login(client, credentials)
    return auth_headers(token)


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    return auth_headers(token)


def _object_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert isinstance(body["data"], dict)
    return cast(dict[str, Any], body["data"])
