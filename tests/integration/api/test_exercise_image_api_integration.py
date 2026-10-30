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

_EXERCISES = "/v1/exercises"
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


async def test_patch_exercise_image_given_public_root_by_ordinary_user_will_auto_sync_empty_forks(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """一般使用者（非 Admin，只要開通 EXERCISE_LIB + FILES）可以直接維護 Public 根項目的
    代表圖片，且同一次請求會自動把圖片指派給仍為空白的既有 Fork，不需要再呼叫額外的同步端點。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=owner_headers,
            json={"name": "一般使用者上傳深蹲", "part": "腿", "exercise_type": "槓鈴"},
        )
    )
    # 建立即分支：POST 回傳的是自己的私人 fork，parent_id 才是公開根項目。
    public_id = cast(int, created["parent_id"])
    own_fork_id = cast(int, created["id"])

    other_headers = await _user_headers(
        async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}
    )
    workout = _object_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=other_headers,
            json={
                "title": "建立另一人的 Fork",
                "start_time": "2026-07-15T01:00:00Z",
                "sets": [{"exercise_id": public_id, "reps": 5, "weight": 100}],
            },
        )
    )
    other_fork_id = cast(int, cast(list[dict[str, Any]], workout["sets"])[0]["exercise_id"])

    response = await async_client.patch(
        f"{_EXERCISES}/{public_id}/image",
        headers=owner_headers,
        files={"file": ("exercise.png", _MINIMAL_PNG, "image/png")},
    )

    image = _object_data(response)
    assert image["filename"] == "exercise.png"
    public_detail = _object_data(await async_client.get(f"{_EXERCISES}/{public_id}", headers=owner_headers))
    assert public_detail["image_url"] == image["url"]

    own_fork = _object_data(await async_client.get(f"{_EXERCISES}/{own_fork_id}", headers=owner_headers))
    assert own_fork["image_url"] == image["url"]
    other_fork = _object_data(await async_client.get(f"{_EXERCISES}/{other_fork_id}", headers=other_headers))
    assert other_fork["image_url"] == image["url"]


async def test_patch_exercise_image_given_shared_image_replaced_will_advance_sync_cursor_for_root_and_forks(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """原地替換共享 FileResource 後，引用它的 root 與 Fork 都要出現在舊 cursor 的同步並帶新 image_url。"""
    headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=headers,
            json={"name": "替換圖片同步深蹲", "part": "腿", "exercise_type": "槓鈴"},
        )
    )
    public_id, fork_id = cast(int, created["parent_id"]), cast(int, created["id"])
    first = _object_data(
        await async_client.patch(
            f"{_EXERCISES}/{public_id}/image", headers=headers, files={"file": ("a.png", _MINIMAL_PNG, "image/png")}
        )
    )
    synced = _object_data(await async_client.get(f"{_EXERCISES}/sync", headers=headers))
    cursor = max(item["updated_at"] for item in synced["items"])

    second = _object_data(
        await async_client.patch(
            f"{_EXERCISES}/{public_id}/image", headers=headers, files={"file": ("b.png", _MINIMAL_PNG, "image/png")}
        )
    )
    after = _object_data(await async_client.get(f"{_EXERCISES}/sync", headers=headers, params={"since": cursor}))

    assert second["url"] != first["url"]
    items = {item["id"]: item for item in after["items"]}
    assert {public_id, fork_id} <= set(items)
    assert items[public_id]["image_url"] == items[fork_id]["image_url"] == second["url"]


async def test_patch_exercise_image_given_own_fork_will_point_to_new_file_without_touching_shared_resource(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """換自己 Fork 的圖片，只改這筆的指向，不動公開根與其他人仍在共用的那個共享 FileResource。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=owner_headers,
            json={"name": "一般使用者自訂圖硬舉", "part": "背", "exercise_type": "槓鈴"},
        )
    )
    public_id = cast(int, created["parent_id"])
    own_fork_id = cast(int, created["id"])

    # 先讓公開根有圖，這次上傳因為 fork 圖片仍是空的，會自動同步，讓 fork 一開始與公開根共用同一個 FileResource。
    shared_image = _object_data(
        await async_client.patch(
            f"{_EXERCISES}/{public_id}/image",
            headers=owner_headers,
            files={"file": ("shared.png", _MINIMAL_PNG, "image/png")},
        )
    )
    fork_before = _object_data(await async_client.get(f"{_EXERCISES}/{own_fork_id}", headers=owner_headers))
    assert fork_before["image_url"] == shared_image["url"]

    own_image = _object_data(
        await async_client.patch(
            f"{_EXERCISES}/{own_fork_id}/image",
            headers=owner_headers,
            files={"file": ("own.png", _MINIMAL_PNG, "image/png")},
        )
    )

    assert own_image["id"] != shared_image["id"]
    fork_after = _object_data(await async_client.get(f"{_EXERCISES}/{own_fork_id}", headers=owner_headers))
    assert fork_after["image_url"] == own_image["url"]
    public_after = _object_data(await async_client.get(f"{_EXERCISES}/{public_id}", headers=owner_headers))
    assert public_after["image_url"] == shared_image["url"]
    # 舊的共享檔案不能被刪除：公開根還在用。
    assert (upload_dir / cast(str, shared_image["url"]).rsplit("/", 1)[-1]).exists()
    assert (upload_dir / cast(str, own_image["url"]).rsplit("/", 1)[-1]).exists()


async def test_patch_exercise_image_given_others_fork_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=owner_headers,
            json={"name": "別人的分支硬拉", "part": "背", "exercise_type": "槓鈴"},
        )
    )
    own_fork_id = cast(int, created["id"])

    intruder_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    response = await async_client.patch(
        f"{_EXERCISES}/{own_fork_id}/image",
        headers=intruder_headers,
        files={"file": ("forbidden.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 403
    assert response.json()["message"] == "只能管理自己 Fork 的代表圖片"
    assert not any(upload_dir.iterdir())


async def test_patch_exercise_image_given_others_fork_by_admin_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """Fork 圖片只有 creator 能改，Admin 也回 403，不寫入檔案且 Fork 圖片不變（known-design §35）。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=owner_headers,
            json={"name": "待審核分支肩推", "part": "肩", "exercise_type": "槓鈴"},
        )
    )
    own_fork_id = cast(int, created["id"])

    admin_headers = await _admin_headers(async_client)
    response = await async_client.patch(
        f"{_EXERCISES}/{own_fork_id}/image",
        headers=admin_headers,
        files={"file": ("moderated.png", _MINIMAL_PNG, "image/png")},
    )

    fork = _object_data(await async_client.get(f"{_EXERCISES}/{own_fork_id}", headers=owner_headers))
    assert response.status_code == 403
    assert response.json()["message"] == "只能管理自己 Fork 的代表圖片"
    assert fork["image_url"] is None
    assert not any(upload_dir.iterdir())


async def test_patch_exercise_image_given_sync_forks_failure_will_not_leave_orphan_file(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回歸測試：換公開根圖片時，若同步空 Fork 那一步失敗（DB 錯誤／連線斷開），已經寫入磁碟
    的新檔案必須被清理，不能留下永遠沒有 DB row 指認、purge_orphans 也掃不到的孤兒檔案。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=owner_headers,
            json={"name": "同步失敗回歸測試引體向上", "part": "背", "exercise_type": "自身重量"},
        )
    )
    public_id = cast(int, created["parent_id"])

    async def _boom(*args: object, **kwargs: object) -> int:
        raise DatabaseError(message="simulated sync-forks failure")

    monkeypatch.setattr(
        "app.features.fitness.repositories.exercise_repo.ExerciseRepository.assign_image_to_empty_forks",
        _boom,
    )

    response = await async_client.patch(
        f"{_EXERCISES}/{public_id}/image",
        headers=owner_headers,
        files={"file": ("exercise.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 500
    assert not any(upload_dir.iterdir())


async def test_patch_exercise_image_given_user_without_files_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB, ModuleCode.FILES})
    created = _object_data(
        await async_client.post(
            _EXERCISES + "/",
            headers=owner_headers,
            json={"name": "沒有檔案模組臥推", "part": "胸", "exercise_type": "槓鈴"},
        )
    )
    public_id = cast(int, created["parent_id"])

    no_files_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB})
    response = await async_client.patch(
        f"{_EXERCISES}/{public_id}/image",
        headers=no_files_headers,
        files={"file": ("forbidden.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 403
    assert not any(upload_dir.iterdir())


async def test_exercise_authorization_matrix_given_foreign_fork_wiki_image_and_admin_routes_will_enforce_boundaries(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """他人 Private Fork 的 GET／PATCH／DELETE 回 404 且不變；另一位具 EXERCISE_LIB+FILES 的 User 可 Wiki 更新
    Public root 圖片；缺 EXERCISE_LIB 或呼叫 Admin 圖片／sync-forks 一律 403 且不寫檔；Admin 可刪除他人 Public root。"""
    modules = {ModuleCode.EXERCISE_LIB, ModuleCode.FILES}
    owner_headers = await _user_headers(async_client, api_user_factory, modules)
    created = _object_data(
        await async_client.post(_EXERCISES + "/", headers=owner_headers, json={"name": "授權矩陣划船", "part": "背"})
    )
    fork_id, root_id = cast(int, created["id"]), cast(int, created["parent_id"])
    other_headers = await _user_headers(async_client, api_user_factory, modules)
    files_only_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.FILES})
    upload = {"file": ("row.png", _MINIMAL_PNG, "image/png")}

    denied = [
        await async_client.get(f"{_EXERCISES}/{fork_id}", headers=other_headers),
        await async_client.patch(f"{_EXERCISES}/{fork_id}", headers=other_headers, json={"name": "竄改"}),
        await async_client.delete(f"{_EXERCISES}/{fork_id}", headers=other_headers),
        await async_client.patch(f"{_EXERCISES}/{root_id}/image", headers=files_only_headers, files=upload),
        await async_client.patch(f"/v1/admin/exercises/{root_id}/image", headers=other_headers, files=upload),
        await async_client.post(f"/v1/admin/exercises/{root_id}/image/sync-forks", headers=other_headers),
    ]
    # 他人 Private Fork 與不存在同回應 404（不洩漏 id 存在性）；其餘權限不足仍是 403
    assert [response.status_code for response in denied] == [404, 404, 404, 403, 403, 403]
    assert not any(upload_dir.iterdir())
    fork = _object_data(await async_client.get(f"{_EXERCISES}/{fork_id}", headers=owner_headers))
    assert fork["name"] == "授權矩陣划船"

    wiki_image = _object_data(
        await async_client.patch(f"{_EXERCISES}/{root_id}/image", headers=other_headers, files=upload)
    )
    root = _object_data(await async_client.get(f"{_EXERCISES}/{root_id}", headers=owner_headers))
    assert root["image_url"] == wiki_image["url"]

    admin_delete = await async_client.delete(f"{_EXERCISES}/{root_id}", headers=await _admin_headers(async_client))
    assert admin_delete.status_code == 200
    assert (await async_client.get(f"{_EXERCISES}/{root_id}", headers=owner_headers)).status_code == 404


async def test_private_exercise_given_admin_uses_regular_routes_will_preserve_owner_boundary(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """Admin 經一般路由讀、改、刪他人 Private Exercise 都回 404（與不存在同回應，不洩漏 id 存在性），資料不變。"""
    owner_headers = await _user_headers(async_client, api_user_factory, {ModuleCode.EXERCISE_LIB})
    created = _object_data(
        await async_client.post(_EXERCISES + "/", headers=owner_headers, json={"name": "私人邊界臥推", "part": "胸"})
    )
    fork_id = cast(int, created["id"])
    admin_headers = await _admin_headers(async_client)

    responses = [
        await async_client.get(f"{_EXERCISES}/{fork_id}", headers=admin_headers),
        await async_client.patch(f"{_EXERCISES}/{fork_id}", headers=admin_headers, json={"name": "管理員改寫"}),
        await async_client.delete(f"{_EXERCISES}/{fork_id}", headers=admin_headers),
    ]

    assert [response.status_code for response in responses] == [404, 404, 404]
    fork = _object_data(await async_client.get(f"{_EXERCISES}/{fork_id}", headers=owner_headers))
    assert fork["name"] == "私人邊界臥推"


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
