"""已遷移的真實資料庫結構與 ORM metadata 一致性。

通用 harness 只確認資料表存在；這裡逐表比對欄位型別／nullable、FK delete action、unique 約束與索引，
讓 migration 與 model 任一邊漏改時能在測試階段被抓到，而不是等到部署。
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Column, Index, Table, UniqueConstraint, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import ReflectedIndex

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

# 比對全部 ORM 資料表（含日後新增者），不再手動維護清單；確實無法比對的表放進 _SKIPPED_TABLES 並寫明原因
_SKIPPED_TABLES: dict[str, str] = {}
_TABLES = tuple(sorted(name for name in Base.metadata.tables if name not in _SKIPPED_TABLES))
_DIALECT = postgresql.dialect()


_CAST_PATTERN = re.compile(r"::[\w\s\[\]\".]+")


def _normalize_default(raw: str | None) -> str | None:
    """把 model 與 PostgreSQL 反射出的 server default 正規化成可比較的字串（去型別轉型、括號、引號與大小寫）。"""
    if raw is None:
        return None
    text = _CAST_PATTERN.sub("", raw).strip().lower()
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    if len(text) >= 2 and text[0] == text[-1] == "'":
        text = text[1:-1]
    return "now()" if text == "current_timestamp" else text


_PREDICATE_CAST_PATTERN = re.compile(
    r"::(?:character varying|timestamp with(?:out)? time zone|double precision|\w+)(?:\[\])?"
)


def _normalize_predicate(raw: str | None) -> str | None:
    """partial index 條件正規化：去型別轉型、括號、空白與大小寫，讓 model 與 pg_get_expr 反射結果可比較。"""
    if raw is None:
        return None
    text = _PREDICATE_CAST_PATTERN.sub("", str(raw)).lower()
    text = re.sub(r"[\s()]", "", text)
    # PostgreSQL 把 `col IN ('a', 'b')` 反射成 `col = ANY (ARRAY['a', 'b'])`，兩者語意相同
    return re.sub(r"(\w+)=anyarray\[(.*?)\]", r"\1in\2", text)


def _model_predicate(index: Any) -> str | None:
    where = index.dialect_options["postgresql"].get("where")
    if where is None:
        return None
    compiled = where.compile(dialect=_DIALECT, compile_kwargs={"literal_binds": True})
    return _normalize_predicate(str(compiled))


def _model_default(column: Any) -> str | None:
    if column.server_default is None:
        return None
    argument = column.server_default.arg
    if isinstance(argument, str):
        return _normalize_default(argument)
    compiled = argument.compile(dialect=_DIALECT, compile_kwargs={"literal_binds": True})
    return _normalize_default(str(compiled))


def _normalize_index_expression(raw: str) -> str:
    """保留運算結構與字串值，只消除隱式文字轉型、非引號大小寫及多餘括號。"""
    quoted = r"('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\")"
    parts = re.split(quoted, raw)
    for position in range(0, len(parts), 2):
        parts[position] = re.sub(r"::(?:character varying|text)\b", "", parts[position].lower())
    tokens = [match.group() for match in re.finditer(quoted + r"|\w+|<>|!=|<=|>=|\|\||::|[^\s]", "".join(parts))]
    while True:
        stack: list[int] = []
        redundant: set[int] = set()
        for position, token in enumerate(tokens):
            if token == "(":
                stack.append(position)
            elif token == ")":
                start = stack.pop()
                outer = start == 0 and position == len(tokens) - 1
                doubled = start > 0 and tokens[start - 1] == "(" and tokens[position + 1 : position + 2] == [")"]
                identifier = (
                    position == start + 2
                    and tokens[start + 1].isidentifier()
                    and (start == 0 or not tokens[start - 1].isidentifier())
                )
                if outer or doubled or identifier:
                    redundant.update((start, position))
        if not redundant:
            return " ".join(tokens)
        tokens = [token for position, token in enumerate(tokens) if position not in redundant]


def _model_index_keys(index: Index) -> tuple[str, ...]:
    keys: list[str] = []
    for expression in index.expressions:
        if isinstance(expression, str):
            raw = expression
        elif isinstance(expression, Column):
            raw = expression.name
        else:
            raw = str(
                expression.compile(dialect=_DIALECT, compile_kwargs={"literal_binds": True, "include_table": False})
            )
        keys.append(_normalize_index_expression(raw))
    return tuple(keys)


def _database_index_keys(index: ReflectedIndex) -> tuple[str, ...]:
    keys: list[str] = []
    for expression in index.get("expressions") or index["column_names"]:
        assert expression is not None, f"索引 {index['name']} 的 expression 未被反射"
        keys.append(_normalize_index_expression(expression))
    return tuple(keys)


def _model_shape(table: Table) -> dict[str, Any]:
    fks = {
        (
            tuple(fk.parent.name for fk in constraint.elements),
            constraint.elements[0].column.table.name,
            tuple(fk.column.name for fk in constraint.elements),
            constraint.ondelete,
        )
        for constraint in table.foreign_key_constraints
    }
    return {
        "columns": {column.name: (column.type.compile(dialect=_DIALECT), column.nullable) for column in table.columns},
        "server_defaults": {column.name: _model_default(column) for column in table.columns},
        "foreign_keys": fks,
        "unique_columns": {
            tuple(sorted(column.name for column in constraint.columns))
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        | {
            tuple(sorted(column.name for column in index.columns))
            for index in table.indexes
            if index.unique and all(isinstance(expression, Column) for expression in index.expressions)
        },
        "index_names": {index.name for index in table.indexes},
        "index_shapes": {
            index.name: (_model_index_keys(index), bool(index.unique), _model_predicate(index))
            for index in table.indexes
        },
    }


def _database_shape(connection: Connection, table_name: str) -> dict[str, Any]:
    inspector = inspect(connection)
    fks = {
        (
            tuple(fk["constrained_columns"]),
            fk["referred_table"],
            tuple(fk["referred_columns"]),
            (fk.get("options") or {}).get("ondelete"),
        )
        for fk in inspector.get_foreign_keys(table_name)
    }
    unique = {tuple(sorted(uq["column_names"])) for uq in inspector.get_unique_constraints(table_name)}
    indexes = inspector.get_indexes(table_name)
    unique |= {
        tuple(sorted(name for name in ix["column_names"] if name is not None))
        for ix in indexes
        if ix.get("unique") and ix["column_names"] and all(name is not None for name in ix["column_names"])
    }
    return {
        "columns": {
            column["name"]: (column["type"].compile(dialect=_DIALECT), column["nullable"])
            for column in inspector.get_columns(table_name)
        },
        "server_defaults": {
            column["name"]: _normalize_default(column.get("default")) for column in inspector.get_columns(table_name)
        },
        "foreign_keys": fks,
        "unique_columns": unique,
        "index_names": {ix["name"] for ix in indexes},
        "index_shapes": {
            ix["name"]: (
                _database_index_keys(ix),
                bool(ix.get("unique")),
                _normalize_predicate((ix.get("dialect_options") or {}).get("postgresql_where")),
            )
            for ix in indexes
        },
    }


def _compare(connection: Connection, table_name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    return _model_shape(Base.metadata.tables[table_name]), _database_shape(connection, table_name)


def _without_identity(defaults: dict[str, str | None]) -> dict[str, str | None]:
    """identity／serial 主鍵在資料庫端反射為 nextval(...)，model 端不宣告 server_default，視為相同。"""
    return {name: None if value and value.startswith("nextval(") else value for name, value in defaults.items()}


@pytest.mark.parametrize("table_name", _TABLES)
async def test_migrated_schema_given_table_will_match_orm_columns_constraints_and_indexes(
    transactional_app: FastAPI, table_name: str
) -> None:
    async with engine.connect() as connection:
        model, database = await connection.run_sync(_compare, table_name)

    assert database["columns"] == model["columns"]
    # server default（含「model 沒宣告、資料庫卻有」）也要一致；identity／serial 主鍵的 nextval 不計入
    assert _without_identity(database["server_defaults"]) == _without_identity(model["server_defaults"])
    assert database["foreign_keys"] == model["foreign_keys"]
    assert database["unique_columns"] == model["unique_columns"]
    assert database["index_names"] >= model["index_names"]
    # 索引的欄位／expression 順序與 unique 旗標也要一致；partial index 的 WHERE 條件也要一致
    assert {name: database["index_shapes"][name] for name in model["index_shapes"]} == model["index_shapes"]


async def test_schema_comparison_given_known_constraints_will_actually_detect_them(transactional_app: FastAPI) -> None:
    """避免比對函式寫成「兩邊都空」而永遠通過：已知的唯一約束與 FK delete action 必須真的出現在真實資料庫。"""
    async with engine.connect() as connection:
        _, members = await connection.run_sync(_compare, "chat_room_members")
        _, snapshots = await connection.run_sync(_compare, "date_invite_locations")

    assert ("room_id", "user_id") in members["unique_columns"]
    assert (("room_id",), "chat_rooms", ("id",), "CASCADE") in members["foreign_keys"]
    assert snapshots["columns"]["location_snapshot"][1] is True

    # server default 比對必須真的看到值，而不是兩邊都空
    async with engine.connect() as connection:
        model_guests, db_guests = await connection.run_sync(_compare, "date_invite_guests")
    assert db_guests["server_defaults"]["status"] == "pending"
    assert model_guests["server_defaults"]["status"] == "pending"


async def test_schema_comparison_given_module_and_profile_tables_will_detect_unique_and_cascade(
    transactional_app: FastAPI,
) -> None:
    """新納入的三張表，其 composite unique、code unique、user_id unique 與 User FK CASCADE 必須真的被比對到。"""
    async with engine.connect() as connection:
        _, access = await connection.run_sync(_compare, "user_module_access")
        _, modules = await connection.run_sync(_compare, "system_modules")
        _, profiles = await connection.run_sync(_compare, "user_profiles")

    assert ("module_id", "user_id") in access["unique_columns"]
    assert (("user_id",), "users", ("id",), "CASCADE") in access["foreign_keys"]
    assert (("module_id",), "system_modules", ("id",), "CASCADE") in access["foreign_keys"]
    assert ("code",) in modules["unique_columns"]
    assert ("user_id",) in profiles["unique_columns"]
    assert (("user_id",), "users", ("id",), "CASCADE") in profiles["foreign_keys"]


async def test_schema_comparison_given_partial_unique_style_code_will_keep_soft_delete_predicate(
    transactional_app: FastAPI,
) -> None:
    """Style code 的 partial unique 必須保留 `deleted_at IS NULL`，soft-delete 後才能重建同 code。"""

    def _partial_indexes(connection: Connection) -> list[Any]:
        return [
            ix
            for ix in inspect(connection).get_indexes("image_transform_styles")
            if ix.get("unique") and ix["column_names"] == ["code"]
        ]

    async with engine.connect() as connection:
        indexes = await connection.run_sync(_partial_indexes)

    assert len(indexes) == 1
    predicate = str(indexes[0]["dialect_options"]["postgresql_where"])
    assert "deleted_at IS NULL" in predicate


async def test_normalize_predicate_given_equivalent_spellings_will_compare_equal() -> None:
    """model 端 `deleted_at IS NULL` 與 PostgreSQL 反射出的 `(deleted_at IS NULL)`、含型別轉型的寫法視為相同。"""
    assert _normalize_predicate("deleted_at IS NULL") == _normalize_predicate("(deleted_at IS NULL)")
    assert _normalize_predicate("status = 'open'") == _normalize_predicate("((status)::text = 'open'::text)")
    assert _normalize_predicate("status IN ('active', 'completed')") == _normalize_predicate(
        "(status)::text = ANY (ARRAY['active'::character varying, 'completed'::character varying]::text[])"
    )
    assert _normalize_predicate("deleted_at IS NULL") != _normalize_predicate("deleted_at IS NOT NULL")
    assert _normalize_predicate(None) is None


async def test_schema_comparison_given_soft_delete_partial_unique_will_compare_predicate(
    transactional_app: FastAPI,
) -> None:
    """軟刪除的 partial unique 必須真的被讀到 WHERE 條件，避免比對函式兩邊都是 None 而永遠通過。"""
    async with engine.connect() as connection:
        model, database = await connection.run_sync(_compare, "finance_accounts")

    partial = {name: shape for name, shape in model["index_shapes"].items() if shape[2] is not None}
    assert partial, "finance_accounts 應至少有一個 partial index"
    assert all("deleted_atisnull" in shape[2] for shape in partial.values())
    assert {name: database["index_shapes"][name] for name in partial} == partial


async def test_schema_comparison_given_username_expression_index_will_compare_expression_and_unique(
    transactional_app: FastAPI,
) -> None:
    async with engine.connect() as connection:
        model, database = await connection.run_sync(_compare, "users")

    expected = ((_normalize_index_expression("lower(username)"),), True, None)
    assert model["index_shapes"]["uq_users_username_lower"] == expected
    assert database["index_shapes"]["uq_users_username_lower"] == expected
    assert ("username",) not in model["unique_columns"]
    assert ("username",) not in database["unique_columns"]
    assert () not in database["unique_columns"]


@pytest.mark.parametrize(
    ("model", "database"),
    [
        ("lower(username)", "lower((username)::text)"),
        ("LOWER(COALESCE(brand, ''))", "lower((COALESCE(brand, ''::character varying))::text)"),
    ],
)
async def test_normalize_index_expression_given_postgresql_text_casts_will_compare_equal(
    model: str, database: str
) -> None:
    assert _normalize_index_expression(model) == _normalize_index_expression(database)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("lower(username)", "username"),
        ("lower(username)", "upper(username)"),
        ("lower(username)", "lower(email)"),
        ("a * (b + c)", "a * b + c"),
        ("coalesce(username, 'Kai')", "coalesce(username, 'kai')"),
        ("username::integer", "username::text"),
    ],
)
async def test_normalize_index_expression_given_different_expressions_will_remain_distinct(
    left: str, right: str
) -> None:
    assert _normalize_index_expression(left) != _normalize_index_expression(right)
