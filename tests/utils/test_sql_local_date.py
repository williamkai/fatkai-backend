"""台北曆日 SQL 表達式：編譯結果須含 PostgreSQL timezone（避免 cast(ts, date) 依 session UTC）。"""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.models import DietLog, WorkoutSession
from app.utils.date_utils import TPE_TZ
from app.utils.sql_local_date import timestamptz_to_tpe_calendar_date

pytestmark = pytest.mark.unit


def test_calendar_date_given_utc_evening_will_return_next_taipei_day() -> None:
    """與 Repository 語意一致：UTC 4/18 深夜 = 台北 4/19 早晨，曆日應為 4/19。"""
    instant = datetime(2026, 4, 18, 23, 55, 0, tzinfo=UTC)
    tpe_date = instant.astimezone(TPE_TZ).date()
    assert tpe_date == date(2026, 4, 19)


def test_calendar_sql_given_diet_column_will_use_tpe_zone() -> None:
    col = timestamptz_to_tpe_calendar_date(DietLog.record_at)
    stmt = select(col).select_from(DietLog).limit(1)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()
    assert "timezone" in sql
    assert TPE_TZ.key in compiled.params.values()


def test_calendar_sql_given_workout_start_time_will_use_tpe_zone() -> None:
    col = timestamptz_to_tpe_calendar_date(WorkoutSession.start_time)
    stmt = select(col).select_from(WorkoutSession).limit(1)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()
    assert "timezone" in sql
    assert TPE_TZ.key in compiled.params.values()
