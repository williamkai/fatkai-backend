"""已遷移的真實資料庫結構與 ORM metadata 一致性（R-083／R-088／R-094／R-101）。

通用 harness 只確認資料表存在；這裡逐表比對欄位型別／nullable、FK delete action、unique 約束與索引，
讓 migration 與 model 任一邊漏改時能在測試階段被抓到，而不是等到部署。
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Table, UniqueConstraint, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection

from app.database.base import Base
from app.database.postgres import engine

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

# 已由各功能審查逐一靜態比對過的資料表；新增功能表時把名稱加進來
_TABLES = (
    "life_calculator_people",
    "life_goals",
    "chat_rooms",
    "chat_room_members",
    "chat_messages",
    "push_subscriptions",
    "image_transform_styles",
    "image_transform_jobs",
    "date_locations",
    "date_invites",
    "date_invite_locations",
    "date_invite_guests",
    "date_invite_responses",
)
_DIALECT = postgresql.dialect()


def _model_shape(table: Table) -> dict[str, Any]:
    fks = {
        (
            tuple(fk.parent.name for fk in constraint.elements),
            constraint.elements[0].column.table.name,
            constraint.ondelete,
        )
        for constraint in table.foreign_key_constraints
    }
    return {
        "columns": {column.name: (column.type.compile(dialect=_DIALECT), column.nullable) for column in table.columns},
        "foreign_keys": fks,
        "unique_columns": {
            tuple(sorted(column.name for column in constraint.columns))
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        | {tuple(sorted(column.name for column in index.columns)) for index in table.indexes if index.unique},
        "index_names": {index.name for index in table.indexes},
    }


def _database_shape(connection: Connection, table_name: str) -> dict[str, Any]:
    inspector = inspect(connection)
    fks = {
        (tuple(fk["constrained_columns"]), fk["referred_table"], (fk.get("options") or {}).get("ondelete"))
        for fk in inspector.get_foreign_keys(table_name)
    }
    unique = {tuple(sorted(uq["column_names"])) for uq in inspector.get_unique_constraints(table_name)}
    indexes = inspector.get_indexes(table_name)
    unique |= {
        tuple(sorted(name for name in ix["column_names"] if name is not None))
        for ix in indexes
        if ix.get("unique") and ix["column_names"]
    }
    return {
        "columns": {
            column["name"]: (column["type"].compile(dialect=_DIALECT), column["nullable"])
            for column in inspector.get_columns(table_name)
        },
        "foreign_keys": fks,
        "unique_columns": unique,
        "index_names": {ix["name"] for ix in indexes},
    }


def _compare(connection: Connection, table_name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    return _model_shape(Base.metadata.tables[table_name]), _database_shape(connection, table_name)


@pytest.mark.parametrize("table_name", _TABLES)
async def test_migrated_schema_given_table_will_match_orm_columns_constraints_and_indexes(
    transactional_app: FastAPI, table_name: str
) -> None:
    async with engine.connect() as connection:
        model, database = await connection.run_sync(_compare, table_name)

    assert database["columns"] == model["columns"]
    assert database["foreign_keys"] == model["foreign_keys"]
    assert database["unique_columns"] == model["unique_columns"]
    assert database["index_names"] >= model["index_names"]


async def test_schema_comparison_given_known_constraints_will_actually_detect_them(transactional_app: FastAPI) -> None:
    """避免比對函式寫成「兩邊都空」而永遠通過：已知的唯一約束與 FK delete action 必須真的出現在真實資料庫。"""
    async with engine.connect() as connection:
        _, members = await connection.run_sync(_compare, "chat_room_members")
        _, snapshots = await connection.run_sync(_compare, "date_invite_locations")

    assert ("room_id", "user_id") in members["unique_columns"]
    assert (("room_id",), "chat_rooms", "CASCADE") in members["foreign_keys"]
    assert snapshots["columns"]["location_snapshot"][1] is True
