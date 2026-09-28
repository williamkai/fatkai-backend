"""safe_constraint_name：從 SQLAlchemy 例外取出 constraint 名稱（asyncpg 與 psycopg 形狀）。"""

from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError

from app.database.postgres import safe_constraint_name


class _AsyncpgUniqueViolationError(Exception):
    constraint_name = "ix_body_metric_logs_client_uuid"


class _TranslatedDbapiError(Exception):
    """SQLAlchemy asyncpg adapter 轉譯後的例外：本身沒有 constraint_name，原始例外在 __cause__。"""


def _asyncpg_shaped_error() -> IntegrityError:
    try:
        raise _TranslatedDbapiError("unique violation") from _AsyncpgUniqueViolationError()
    except _TranslatedDbapiError as translated:
        return IntegrityError("INSERT", {}, translated)


@pytest.mark.unit
def test_safe_constraint_name_given_asyncpg_wrapped_error_will_read_cause() -> None:
    """asyncpg 的 constraint_name 在轉譯例外的 __cause__ 上；原本只看 orig 與 orig.diag 會取不到。"""
    assert safe_constraint_name(_asyncpg_shaped_error()) == "ix_body_metric_logs_client_uuid"


@pytest.mark.unit
def test_safe_constraint_name_given_psycopg_diag_will_read_diag() -> None:
    orig = SimpleNamespace(diag=SimpleNamespace(constraint_name="uq_body_metric_user_date"))
    error = IntegrityError("INSERT", {}, Exception())
    error.orig = orig  # type: ignore[assignment]
    assert safe_constraint_name(error) == "uq_body_metric_user_date"


@pytest.mark.unit
def test_safe_constraint_name_given_unsafe_identifier_will_return_none() -> None:
    orig = SimpleNamespace(constraint_name="bad name; drop")
    error = IntegrityError("INSERT", {}, Exception())
    error.orig = orig  # type: ignore[assignment]
    assert safe_constraint_name(error) is None
