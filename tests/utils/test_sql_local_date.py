"""台北曆日 SQL 表達式：編譯結果須含 PostgreSQL timezone（避免 cast(ts, date) 依 session UTC）。"""

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.models import DietLog, WorkoutSession
from app.utils.date_utils import TPE_TZ
from app.utils.sql_local_date import timestamptz_to_tpe_calendar_date


def test_cross_utc_midnight_instant_is_next_calendar_day_in_taipei() -> None:
    """與 Repository 語意一致：UTC 4/18 深夜 = 台北 4/19 早晨，曆日應為 4/19。"""
    instant = datetime(2026, 4, 18, 23, 55, 0, tzinfo=UTC)
    tpe_date = instant.astimezone(TPE_TZ).date()
    assert tpe_date == date(2026, 4, 19)


def test_timestamptz_to_tpe_calendar_date_uses_tpe_zone_on_diet_column() -> None:
    col = timestamptz_to_tpe_calendar_date(DietLog.record_at)
    stmt = select(col).select_from(DietLog).limit(1)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()
    assert "timezone" in sql
    assert TPE_TZ.key in compiled.params.values()


def test_timestamptz_to_tpe_calendar_date_on_workout_start_time() -> None:
    col = timestamptz_to_tpe_calendar_date(WorkoutSession.start_time)
    stmt = select(col).select_from(WorkoutSession).limit(1)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()
    assert "timezone" in sql
    assert TPE_TZ.key in compiled.params.values()
