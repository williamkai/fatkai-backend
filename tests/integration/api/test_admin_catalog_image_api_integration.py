from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_FOOD_ITEMS = "/v1/food-items"
_ADMIN_FOOD_ITEMS = "/v1/admin/food-items"
_EXERCISES = "/v1/exercises"
_ADMIN_EXERCISES = "/v1/admin/exercises"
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


@pytest.mark.parametrize(
    ("image_path", "sync_path"),
    [
        (
            "/v1/admin/food-items/{food_id}/image",
            "/v1/admin/food-items/{food_id}/image/sync-forks",
        ),
        (
            "/v1/admin/exercises/{exercise_id}/image",
            "/v1/admin/exercises/{exercise_id}/image/sync-forks",
        ),
    ],
)
async def test_admin_catalog_image_openapi_given_shared_asset_will_document_live_reference(
    async_client: AsyncClient,
    image_path: str,
    sync_path: str,
) -> None:
    paths = (await async_client.get("/openapi.json")).json()["paths"]

    patch_description = paths[image_path]["patch"]["description"]
    assert "shared live image" in patch_description
    assert "FileResource ID" in patch_description
    sync_description = paths[sync_path]["post"]["description"]
    assert "仍為空白" in sync_description
    assert "最新圖片" in sync_description


async def test_patch_food_image_given_public_food_item_will_upload_and_display_image(
    async_client: AsyncClient,
    upload_dir: Path,
) -> None:
    headers = await _admin_headers(async_client)
    created = _object_data(await async_client.post(_FOOD_ITEMS + "/", headers=headers, json=_food_payload()))
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    food_id = cast(int, created["parent_id"])

    response = await async_client.patch(
        f"{_ADMIN_FOOD_ITEMS}/{food_id}/image",
        headers=headers,
        files={"file": ("food.png", _MINIMAL_PNG, "image/png")},
    )

    image = _object_data(response)
    assert image["filename"] == "food.png"
    assert isinstance(image["id"], int)
    image_url = cast(str, image["url"])
    assert (upload_dir / image_url.rsplit("/", 1)[-1]).read_bytes() == _MINIMAL_PNG
    detail = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{food_id}", headers=headers))
    assert detail["image_url"] == image_url


async def test_patch_food_image_given_existing_public_image_will_preserve_file_resource_id(
    async_client: AsyncClient,
    upload_dir: Path,
) -> None:
    headers = await _admin_headers(async_client)
    created = _object_data(await async_client.post(_FOOD_ITEMS + "/", headers=headers, json=_food_payload()))
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    food_id = cast(int, created["parent_id"])
    first = _object_data(
        await async_client.patch(
            f"{_ADMIN_FOOD_ITEMS}/{food_id}/image",
            headers=headers,
            files={"file": ("first.png", _MINIMAL_PNG, "image/png")},
        )
    )

    second = _object_data(
        await async_client.patch(
            f"{_ADMIN_FOOD_ITEMS}/{food_id}/image",
            headers=headers,
            files={"file": ("second.png", _MINIMAL_PNG, "image/png")},
        )
    )

    assert second["id"] == first["id"]
    assert second["url"] != first["url"]
    assert not (upload_dir / cast(str, first["url"]).rsplit("/", 1)[-1]).exists()
    assert (upload_dir / cast(str, second["url"]).rsplit("/", 1)[-1]).read_bytes() == _MINIMAL_PNG


async def test_sync_food_image_given_empty_private_fork_will_assign_public_file_resource(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public_food = _object_data(await async_client.post(_FOOD_ITEMS + "/", headers=admin_headers, json=_food_payload()))
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    food_id = cast(int, public_food["parent_id"])
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, credentials))
    log = _object_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=user_headers,
            json={"food_item_id": food_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )
    fork_id = cast(int, log["food_item_id"])
    assert _object_data(await async_client.get(f"{_FOOD_ITEMS}/{fork_id}", headers=user_headers))["image_url"] is None
    image = _object_data(
        await async_client.patch(
            f"{_ADMIN_FOOD_ITEMS}/{food_id}/image",
            headers=admin_headers,
            files={"file": ("food.png", _MINIMAL_PNG, "image/png")},
        )
    )
    after_upload = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{fork_id}", headers=user_headers))
    assert after_upload["image_url"] is None

    response = await async_client.post(f"{_ADMIN_FOOD_ITEMS}/{food_id}/image/sync-forks", headers=admin_headers)

    # 這裡有兩筆 fork 建立當下圖片都還不存在，都需要靠 sync-forks 補上：
    # admin 自己的（建立即分支自動產生）與 credentials 的（diet-log 建立，早於圖片上傳）。
    assert _object_data(response) == {"updated_count": 2}
    fork = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{fork_id}", headers=user_headers))
    assert fork["image_url"] == image["url"]
    assert any(upload_dir.iterdir())


async def test_create_food_fork_given_public_image_will_copy_file_resource_without_manual_sync(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public_food = _object_data(await async_client.post(_FOOD_ITEMS + "/", headers=admin_headers, json=_food_payload()))
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    # 這個 fork 建立當下圖片還不存在（image_file_id 為 null），下面上傳圖片不會回填給它，
    # 所以稍後 sync-forks 仍然會抓到它、把 updated_count 從 0 變成 1——這是新增的公開即分支行為，
    # 不影響本測試真正要驗證的重點：diet-log 建立的 fork 在「建立當下」就直接共用了圖片，不用手動 sync。
    food_id = cast(int, public_food["parent_id"])
    image = _object_data(
        await async_client.patch(
            f"{_ADMIN_FOOD_ITEMS}/{food_id}/image",
            headers=admin_headers,
            files={"file": ("food.png", _MINIMAL_PNG, "image/png")},
        )
    )
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, credentials))

    log = _object_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=user_headers,
            json={"food_item_id": food_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )

    fork = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{cast(int, log['food_item_id'])}", headers=user_headers))
    assert fork["image_url"] == image["url"]
    synced = _object_data(
        await async_client.post(f"{_ADMIN_FOOD_ITEMS}/{food_id}/image/sync-forks", headers=admin_headers)
    )
    assert synced == {"updated_count": 1}
    assert any(upload_dir.iterdir())


async def test_replace_food_image_given_shared_fork_will_show_latest_admin_asset(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public = _object_data(await async_client.post(_FOOD_ITEMS + "/", headers=admin_headers, json=_food_payload()))
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    food_id = cast(int, public["parent_id"])
    image_endpoint = f"{_ADMIN_FOOD_ITEMS}/{food_id}/image"
    first = await _patch_image(async_client, image_endpoint, admin_headers, "food-first.png")
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, credentials))
    log = _object_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=user_headers,
            json={"food_item_id": food_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )

    second = await _patch_image(async_client, image_endpoint, admin_headers, "food-second.png")
    fork = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{log['food_item_id']}", headers=user_headers))

    assert first["id"] == second["id"]
    assert first["url"] != second["url"] == fork["image_url"]
    assert {path.name for path in upload_dir.iterdir()} == {cast(str, second["url"]).rsplit("/", 1)[-1]}


async def test_patch_food_image_given_regular_user_will_return_access_denied_without_writing_file(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public_food = _object_data(await async_client.post(_FOOD_ITEMS + "/", headers=admin_headers, json=_food_payload()))
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.patch(
        f"{_ADMIN_FOOD_ITEMS}/{cast(int, public_food['id'])}/image",
        headers=user_headers,
        files={"file": ("forbidden.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 403
    assert response.json()["message"] == "權限不足：需要管理員權限"
    assert not any(upload_dir.iterdir())


async def test_patch_exercise_image_given_public_exercise_will_upload_and_display_image(
    async_client: AsyncClient,
    upload_dir: Path,
) -> None:
    headers = await _admin_headers(async_client)
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=headers,
            json={"name": "Admin 圖片深蹲", "part": "腿", "exercise_type": "槓鈴"},
        )
    )
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    exercise_id = cast(int, created["parent_id"])

    response = await async_client.patch(
        f"{_ADMIN_EXERCISES}/{exercise_id}/image",
        headers=headers,
        files={"file": ("exercise.png", _MINIMAL_PNG, "image/png")},
    )

    image = _object_data(response)
    image_url = cast(str, image["url"])
    assert image["filename"] == "exercise.png"
    assert (upload_dir / image_url.rsplit("/", 1)[-1]).read_bytes() == _MINIMAL_PNG
    detail = _object_data(await async_client.get(f"{_EXERCISES}/{exercise_id}", headers=headers))
    assert detail["image_url"] == image_url


async def test_patch_exercise_image_given_existing_image_will_preserve_id_without_disk_orphan(
    async_client: AsyncClient,
    upload_dir: Path,
) -> None:
    headers = await _admin_headers(async_client)
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=headers,
            json={"name": "Admin 替換硬舉", "part": "背", "exercise_type": "槓鈴"},
        )
    )
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    exercise_id = cast(int, created["parent_id"])
    endpoint = f"{_ADMIN_EXERCISES}/{exercise_id}/image"
    first = _object_data(
        await async_client.patch(endpoint, headers=headers, files={"file": ("first.png", _MINIMAL_PNG, "image/png")})
    )

    second = _object_data(
        await async_client.patch(endpoint, headers=headers, files={"file": ("second.png", _MINIMAL_PNG, "image/png")})
    )

    assert second["id"] == first["id"]
    assert second["url"] != first["url"]
    assert {path.name for path in upload_dir.iterdir()} == {cast(str, second["url"]).rsplit("/", 1)[-1]}


async def test_sync_exercise_image_given_empty_private_fork_will_assign_public_file_resource(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public_exercise = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=admin_headers,
            json={"name": "Admin 同步硬舉", "part": "背", "exercise_type": "槓鈴"},
        )
    )
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    exercise_id = cast(int, public_exercise["parent_id"])
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.WORKOUT_LOG, ModuleCode.EXERCISE_LIB})
    )
    user_headers = auth_headers(await async_login(async_client, credentials))
    workout = _object_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=user_headers,
            json={
                "title": "建立 Private Exercise Fork",
                "start_time": "2026-07-15T01:00:00Z",
                "sets": [{"exercise_id": exercise_id, "reps": 5, "weight": 100}],
            },
        )
    )
    fork_id = cast(int, cast(list[dict[str, Any]], workout["sets"])[0]["exercise_id"])
    image = _object_data(
        await async_client.patch(
            f"{_ADMIN_EXERCISES}/{exercise_id}/image",
            headers=admin_headers,
            files={"file": ("exercise.png", _MINIMAL_PNG, "image/png")},
        )
    )

    response = await async_client.post(
        f"{_ADMIN_EXERCISES}/{exercise_id}/image/sync-forks",
        headers=admin_headers,
    )

    # 這裡有兩筆 fork 建立當下圖片都還不存在，都需要靠 sync-forks 補上：
    # admin 自己的（建立即分支自動產生）與 credentials 的（訓練紀錄建立，早於圖片上傳）。
    assert _object_data(response) == {"updated_count": 2}
    fork = _object_data(await async_client.get(f"{_EXERCISES}/{fork_id}", headers=user_headers))
    assert fork["image_url"] == image["url"]
    assert any(upload_dir.iterdir())


async def test_replace_exercise_image_given_shared_fork_will_show_latest_admin_asset(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=admin_headers,
            json={"name": "Admin shared image動作", "part": "背", "exercise_type": "槓鈴"},
        )
    )
    # 建立即分支：POST 回傳的是 admin 自己的私人 fork，parent_id 才是公開根項目。
    exercise_id = cast(int, public["parent_id"])
    image_endpoint = f"{_ADMIN_EXERCISES}/{exercise_id}/image"
    first = await _patch_image(async_client, image_endpoint, admin_headers, "exercise-first.png")
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.WORKOUT_LOG, ModuleCode.EXERCISE_LIB})
    )
    user_headers = auth_headers(await async_login(async_client, credentials))
    workout = _object_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=user_headers,
            json={"start_time": "2026-07-19T01:00:00Z", "sets": [{"exercise_id": exercise_id, "reps": 5}]},
        )
    )
    fork_id = cast(int, cast(list[dict[str, Any]], workout["sets"])[0]["exercise_id"])

    second = await _patch_image(async_client, image_endpoint, admin_headers, "exercise-second.png")
    fork = _object_data(await async_client.get(f"{_EXERCISES}/{fork_id}", headers=user_headers))

    assert first["id"] == second["id"]
    assert first["url"] != second["url"] == fork["image_url"]
    assert {path.name for path in upload_dir.iterdir()} == {cast(str, second["url"]).rsplit("/", 1)[-1]}


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    return auth_headers(token)


async def _patch_image(
    client: AsyncClient,
    endpoint: str,
    headers: dict[str, str],
    filename: str,
) -> dict[str, Any]:
    return _object_data(
        await client.patch(
            endpoint,
            headers=headers,
            files={"file": (filename, _MINIMAL_PNG, "image/png")},
        )
    )


def _food_payload() -> dict[str, object]:
    return {
        "name": "Admin 圖片雞胸肉",
        "brand": "Fatkai",
        "serving_amount": 100,
        "serving_unit": "g",
        "total_servings": 1,
        "calories": 165,
        "protein": 31,
        "fat": 3.6,
        "carbohydrates": 0,
    }


def _object_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert isinstance(body["data"], dict)
    return cast(dict[str, Any], body["data"])


async def test_bulk_sync_food_image_given_empty_forks_will_preview_then_assign(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public_food = _object_data(await async_client.post(_FOOD_ITEMS + "/", headers=admin_headers, json=_food_payload()))
    food_id = cast(int, public_food["parent_id"])
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, credentials))
    log = _object_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=user_headers,
            json={"food_item_id": food_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )
    fork_id = cast(int, log["food_item_id"])
    image = await _patch_image(async_client, f"{_ADMIN_FOOD_ITEMS}/{food_id}/image", admin_headers, "food.png")
    bulk_path = f"{_ADMIN_FOOD_ITEMS}/image/sync-forks"

    preview = _object_data(await async_client.post(bulk_path, headers=admin_headers, params={"dry_run": True}))

    assert preview["dry_run"] is True
    assert preview["file_image_count"] >= 2
    assert preview["updated_count"] >= 2
    untouched = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{fork_id}", headers=user_headers))
    assert untouched["image_url"] is None

    applied = _object_data(await async_client.post(bulk_path, headers=admin_headers))

    assert applied["dry_run"] is False
    assert applied["updated_count"] == preview["updated_count"]
    fork = _object_data(await async_client.get(f"{_FOOD_ITEMS}/{fork_id}", headers=user_headers))
    assert fork["image_url"] == image["url"]
    again = _object_data(await async_client.post(bulk_path, headers=admin_headers))
    assert again["updated_count"] == 0


async def test_bulk_sync_exercise_image_given_empty_forks_will_assign_public_image(
    async_client: AsyncClient,
    upload_dir: Path,
) -> None:
    admin_headers = await _admin_headers(async_client)
    public_exercise = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=admin_headers,
            json={"name": "Admin 批量同步深蹲", "part": "腿", "exercise_type": "槓鈴"},
        )
    )
    exercise_id = cast(int, public_exercise["parent_id"])
    fork_id = cast(int, public_exercise["id"])
    image = await _patch_image(async_client, f"{_ADMIN_EXERCISES}/{exercise_id}/image", admin_headers, "exercise.png")
    bulk_path = f"{_ADMIN_EXERCISES}/image/sync-forks"

    applied = _object_data(await async_client.post(bulk_path, headers=admin_headers))

    assert applied["dry_run"] is False
    assert applied["updated_count"] >= 1
    fork = _object_data(await async_client.get(f"{_EXERCISES}/{fork_id}", headers=admin_headers))
    assert fork["image_url"] == image["url"]
    again = _object_data(await async_client.post(bulk_path, headers=admin_headers))
    assert again["updated_count"] == 0


async def test_bulk_sync_image_given_regular_user_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    for path in (f"{_ADMIN_FOOD_ITEMS}/image/sync-forks", f"{_ADMIN_EXERCISES}/image/sync-forks"):
        assert (await async_client.post(path, headers=headers)).status_code == 403
