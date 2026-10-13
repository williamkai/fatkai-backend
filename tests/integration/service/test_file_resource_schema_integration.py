"""FileResource 資料表契約：以 Alembic 建出的真實 schema 檢查欄位、FK 與索引（R-023）。"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Connection, inspect
from sqlalchemy.exc import IntegrityError

from app.features.file.constants import ORIGINAL_FILENAME_MAX_LENGTH, PURPOSE_MAX_LENGTH
from app.features.file.models.file_resource import FileResource
from app.shared.constants import FilePurpose
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_TABLE = "file_resources"
# 與 model 的 String(2048)／String(50) 一致
_URL_MAX_LENGTH = 2048
_FILE_TYPE_MAX_LENGTH = 50


def _describe(connection: Connection) -> dict[str, Any]:
    inspector = inspect(connection)
    return {
        "columns": {column["name"]: column for column in inspector.get_columns(_TABLE)},
        "foreign_keys": inspector.get_foreign_keys(_TABLE),
        "indexed": {tuple(index["column_names"]) for index in inspector.get_indexes(_TABLE)},
    }


async def test_file_resources_given_migrated_schema_will_match_model_contract(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        connection = await session.connection()
        schema = await connection.run_sync(_describe)

    columns = schema["columns"]
    assert columns["url"]["type"].length == _URL_MAX_LENGTH
    assert columns["url"]["nullable"] is False
    assert (columns["filename"]["type"].length, columns["filename"]["nullable"]) == (ORIGINAL_FILENAME_MAX_LENGTH, True)
    assert (columns["file_type"]["type"].length, columns["file_type"]["nullable"]) == (_FILE_TYPE_MAX_LENGTH, True)
    assert (columns["purpose"]["type"].length, columns["purpose"]["nullable"]) == (PURPOSE_MAX_LENGTH, False)
    assert "attachment" in str(columns["purpose"]["default"])
    assert columns["user_id"]["nullable"] is False

    user_fk = next(fk for fk in schema["foreign_keys"] if fk["constrained_columns"] == ["user_id"])
    assert (user_fk["referred_table"], user_fk["referred_columns"]) == ("users", ["id"])
    assert user_fk["options"].get("ondelete") == "CASCADE"
    assert {("user_id",), ("purpose",), ("created_at",)}.issubset(schema["indexed"])


async def test_file_resources_given_duplicate_url_will_be_rejected_by_unique_index(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """S22：磁碟檔案以 url（檔名）對應，同一 url 只能登記一列，避免刪除一列連帶刪掉另一列仍引用的檔案。"""
    credentials = await api_user_factory.create()
    url = "a" * 32 + ".webp"

    async with transactional_session_factory() as session:
        session.add(FileResource(user_id=credentials.user_id, url=url, purpose=FilePurpose.ATTACHMENT.value))
        await session.flush()
        session.add(FileResource(user_id=credentials.user_id, url=url, purpose=FilePurpose.ATTACHMENT.value))

        with pytest.raises(IntegrityError, match="uq_file_resources_url"):
            await session.flush()
