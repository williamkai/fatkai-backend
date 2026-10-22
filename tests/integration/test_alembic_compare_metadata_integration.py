"""以 Alembic compare_metadata 守門：已 migrate 到 head 的資料庫必須與 Base.metadata 零差異。

補強 test_schema_matches_models.py 的手寫逐表比對：這裡使用 Alembic autogenerate 同一套比對器，
涵蓋資料表增減、欄位型別／nullable／server_default／comment、索引（含 partial where 與 expression）、
unique、check 與 FK ondelete。任一邊漏改（模型改了沒產 migration，或反之）都會在測試階段失敗。
"""

from __future__ import annotations

from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi import FastAPI
from sqlalchemy import Column, Integer, MetaData, Table
from sqlalchemy.engine import Connection

import app.models  # noqa: F401  # 先載入全部 ORM model，Base.metadata 才含所有資料表
from app.database.base import Base
from app.database.postgres import engine

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

# Alembic 自己的版本表不在 Base.metadata，反射時會被誤判為「多出來的表」，屬比對雜訊
_ALEMBIC_VERSION_TABLE = "alembic_version"


def _include_object(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
    """排除 Alembic 版本表（只存在於資料庫端，不屬於 ORM metadata）。"""
    return not (type_ == "table" and name == _ALEMBIC_VERSION_TABLE)


def _collect_diffs(connection: Connection, metadata: MetaData = Base.metadata) -> list[Any]:
    # 與 deploy/migrations/env.py 的 do_run_migrations 相同：compare_server_default=True；
    # compare_type 預設已開啟，此處明示以免日後預設改變。
    context = MigrationContext.configure(
        connection,
        opts={
            "compare_type": True,
            "compare_server_default": True,
            "include_object": _include_object,
        },
    )
    return list(compare_metadata(context, metadata))


async def test_migrated_schema_given_head_will_have_no_diff_against_orm_metadata(
    transactional_app: FastAPI,
) -> None:
    async with engine.connect() as connection:
        diffs = await connection.run_sync(_collect_diffs)

    report = "\n".join(f"  - {diff!r}" for diff in diffs)
    assert not diffs, f"migration 結果與 ORM metadata 出現 {len(diffs)} 項漂移，請補 migration 或修正模型：\n{report}"


async def test_compare_metadata_given_model_drift_will_detect_it(transactional_app: FastAPI) -> None:
    """避免比對器寫成永遠通過：用獨立 MetaData 模擬「模型多一欄、多一張表」，必須被偵測（不污染全域 Base.metadata）。"""
    probe = MetaData()
    users = Table("users", probe, Column("id", Integer, primary_key=True), Column("__drift_probe__", Integer))
    assert users is not None
    Table("__drift_probe_table__", probe, Column("id", Integer, primary_key=True))

    def _diff_kinds(connection: Connection) -> set[str]:
        context = MigrationContext.configure(connection, opts={"include_object": _include_object})
        return {diff[0] for diff in compare_metadata(context, probe) if isinstance(diff, tuple)}

    async with engine.connect() as connection:
        kinds = await connection.run_sync(_diff_kinds)

    assert {"add_table", "add_column"} <= kinds
