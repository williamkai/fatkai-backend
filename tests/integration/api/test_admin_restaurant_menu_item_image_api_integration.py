"""Menu Item 代表圖片 API：issue #17 第 4 節情境 1、2、3、4、6。"""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.utils.date_utils import now_utc
from tests.integration.api.restaurant_test_support import ADMIN_MENU_ITEMS, admin_headers, create_menu_item, data_of

_ADMIN_FILES = f"{settings.API_V1_STR}/admin/files"
# 與其他圖片測試檔相同，各自保存最小合法 PNG，不跨測試檔匯入
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF"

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


async def test_upload_menu_item_image_given_item_without_image_will_attach_new_file(
    async_client: AsyncClient, upload_dir: Path
) -> None:
    """停用中的菜色仍可上傳，單筆與列表皆回傳代表圖片且修改時間更新。"""
    headers = await admin_headers(async_client)
    item = await create_menu_item(async_client, headers, is_active=False)
    assert item["image_url"] is None

    image = await _upload_image(async_client, headers, item["id"])
    detail = data_of(await async_client.get(f"{ADMIN_MENU_ITEMS}{item['id']}", headers=headers))
    listed = data_of(await async_client.get(ADMIN_MENU_ITEMS, headers=headers))["items"]

    assert set(image) == {"id", "url", "filename"}
    assert isinstance(image["id"], int)
    assert image["filename"] == "menu-item.png"
    assert image["url"].startswith(f"{settings.API_V1_STR}/files/public/")
    assert detail["image_url"] == image["url"]
    assert detail["is_active"] is False
    assert next(row for row in listed if row["id"] == item["id"])["image_url"] == image["url"]
    assert datetime.fromisoformat(detail["updated_at"]) > datetime.fromisoformat(item["updated_at"])
    assert (upload_dir / image["url"].rsplit("/", 1)[-1]).read_bytes() == _MINIMAL_PNG
    assert (await async_client.get(image["url"])).status_code == 200


async def test_upload_menu_item_image_given_existing_image_will_replace_file_in_place(
    async_client: AsyncClient, upload_dir: Path
) -> None:
    """替換保留檔案 ID，移除舊實體檔，並將菜色移至預設列表最前面。"""
    headers = await admin_headers(async_client)
    item = await create_menu_item(async_client, headers)
    first = await _upload_image(async_client, headers, item["id"])
    old_detail = data_of(await async_client.get(f"{ADMIN_MENU_ITEMS}{item['id']}", headers=headers))
    await create_menu_item(async_client, headers, name="另一道菜")
    previous_path = upload_dir / first["url"].rsplit("/", 1)[-1]
    assert previous_path.exists()

    second = await _upload_image(async_client, headers, item["id"], filename="replacement.jpg", content=_JPEG)
    detail = data_of(await async_client.get(f"{ADMIN_MENU_ITEMS}{item['id']}", headers=headers))
    listed = data_of(await async_client.get(ADMIN_MENU_ITEMS, headers=headers))["items"]

    assert second["id"] == first["id"]
    assert second["url"] != first["url"]
    assert second["filename"] == "replacement.jpg"
    assert detail["image_url"] == second["url"]
    assert datetime.fromisoformat(detail["updated_at"]) > datetime.fromisoformat(old_detail["updated_at"])
    assert listed[0]["id"] == item["id"]
    assert listed[0]["image_url"] == second["url"]
    assert not previous_path.exists()
    assert (await async_client.get(first["url"])).status_code == 404
    assert (await async_client.get(second["url"])).content == _JPEG
    assert len(list(upload_dir.iterdir())) == 1


@pytest.mark.parametrize(
    ("filename", "content", "content_type", "message"),
    [
        ("invalid.txt", b"plain text", "text/plain", "檔案內容不是有效的圖片格式"),
        ("mismatch.png", _JPEG, "image/png", "檔案內容與宣告的格式不一致"),
    ],
)
async def test_upload_menu_item_image_given_invalid_file_will_keep_existing_image(
    async_client: AsyncClient,
    upload_dir: Path,
    filename: str,
    content: bytes,
    content_type: str,
    message: str,
) -> None:
    """格式不符與宣告不一致皆保留原圖，磁碟不留下新檔。"""
    headers = await admin_headers(async_client)
    item = await create_menu_item(async_client, headers)
    original = await _upload_image(async_client, headers, item["id"])
    previous_files = set(upload_dir.iterdir())

    response = await async_client.patch(
        f"{ADMIN_MENU_ITEMS}{item['id']}/image",
        headers=headers,
        files={"file": (filename, content, content_type)},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "BIZ_RULE_VIOLATION"
    assert response.json()["message"] == message
    detail = data_of(await async_client.get(f"{ADMIN_MENU_ITEMS}{item['id']}", headers=headers))
    assert detail["image_url"] == original["url"]
    assert set(upload_dir.iterdir()) == previous_files
    assert (await async_client.get(original["url"])).content == _MINIMAL_PNG


@pytest.mark.parametrize("deleted", [False, True], ids=["missing", "soft-deleted"])
async def test_upload_menu_item_image_given_missing_or_deleted_item_will_return_404(
    async_client: AsyncClient, upload_dir: Path, deleted: bool
) -> None:
    """不存在與已軟刪除的菜色在寫檔前皆拒絕。"""
    headers = await admin_headers(async_client)
    item_id = 999999
    if deleted:
        item = await create_menu_item(async_client, headers)
        item_id = item["id"]
        data_of(await async_client.delete(f"{ADMIN_MENU_ITEMS}{item_id}", headers=headers))

    response = await async_client.patch(
        f"{ADMIN_MENU_ITEMS}{item_id}/image",
        headers=headers,
        files={"file": ("menu-item.png", _MINIMAL_PNG, "image/png")},
    )

    assert response.status_code == 404
    assert response.json()["code"] == "RES_NOT_FOUND"
    assert response.json()["message"] == "菜色不存在或已刪除"
    assert not any(upload_dir.iterdir())


async def test_admin_files_given_menu_item_images_will_treat_them_as_bound(
    async_client: AsyncClient, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """有效與已軟刪除菜色的圖片均受使用中守衛保護，超過 grace 仍不被清除。"""
    headers = await admin_headers(async_client)
    active = await create_menu_item(async_client, headers)
    deleted = await create_menu_item(async_client, headers, name="待刪菜色")
    images = [
        await _upload_image(async_client, headers, active["id"]),
        await _upload_image(async_client, headers, deleted["id"]),
    ]
    data_of(await async_client.delete(f"{ADMIN_MENU_ITEMS}{deleted['id']}", headers=headers))
    image_ids = {image["id"] for image in images}

    all_files = data_of(await async_client.get(f"{_ADMIN_FILES}/", headers=headers))["items"]
    bound = data_of(await async_client.get(f"{_ADMIN_FILES}/", headers=headers, params={"bound_status": "bound"}))
    orphans = data_of(await async_client.get(f"{_ADMIN_FILES}/", headers=headers, params={"bound_status": "orphan"}))

    assert image_ids <= {row["id"] for row in all_files if row["is_bound"] is True}
    assert image_ids <= {row["id"] for row in bound["items"] if row["is_bound"] is True}
    assert image_ids.isdisjoint({row["id"] for row in orphans["items"]})
    for image in images:
        response = await async_client.delete(f"{_ADMIN_FILES}/{image['id']}", headers=headers)
        assert response.status_code == 403
        assert response.json()["code"] == "AUTH_ACCESS_DENIED"
        assert response.json()["message"] == "此檔案仍被使用中，請先從內容中移除後再刪除"
    purge_time = now_utc() + timedelta(hours=25)
    monkeypatch.setattr("app.use_cases.file.admin_file_use_case.now_utc", lambda: purge_time)
    purged = data_of(await async_client.delete(f"{_ADMIN_FILES}/purge-orphans", headers=headers))
    assert purged == {"deleted_count": 0, "failed_files": []}
    assert len(list(upload_dir.iterdir())) == 2
    for image in images:
        assert (await async_client.get(image["url"])).status_code == 200


async def _upload_image(
    client: AsyncClient,
    headers: dict[str, str],
    menu_item_id: int,
    *,
    filename: str = "menu-item.png",
    content: bytes = _MINIMAL_PNG,
) -> dict[str, Any]:
    content_type = "image/jpeg" if content == _JPEG else "image/png"
    return data_of(
        await client.patch(
            f"{ADMIN_MENU_ITEMS}{menu_item_id}/image",
            headers=headers,
            files={"file": (filename, content, content_type)},
        )
    )
