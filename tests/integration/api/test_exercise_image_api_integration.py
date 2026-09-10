from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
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


async def _user_headers(
    client: AsyncClient,
    api_user_factory: ApiUserFactory,
    module_codes: set[ModuleCode],
) -> dict[str, str]:
    credentials = await api_user_factory.create(module_codes=frozenset(module_codes))
    token = await async_login(client, credentials)
    return auth_headers(token)


def _object_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert isinstance(body["data"], dict)
    return cast(dict[str, Any], body["data"])
