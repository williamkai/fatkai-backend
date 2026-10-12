"""date_utils 單元測試：UTC 瞬間 vs 台北曆日語意。"""

from datetime import UTC, date, datetime

import pytest

from app.utils.date_utils import TPE_TZ, UTC_TZ, now_tpe, now_utc, to_tpe_calendar_date, to_tpe_datetime, today_tpe


@pytest.mark.unit
def test_now_utc_given_clock_will_return_utc_aware_datetime() -> None:
    dt = now_utc()
    assert dt.tzinfo is not None
    assert dt.tzinfo == UTC_TZ


@pytest.mark.unit
def test_now_tpe_given_clock_will_return_tpe_aware_datetime() -> None:
    dt = now_tpe()
    assert dt.tzinfo == TPE_TZ


@pytest.mark.unit
def test_today_tpe_given_clock_will_match_now_tpe_calendar_date() -> None:
    assert today_tpe() == now_tpe().date()


@pytest.mark.unit
def test_calendar_date_given_utc_evening_will_differ_from_tpe_calendar() -> None:
    """UTC 4/18 17:30 = 台北 4/19 01:30；說明為何不可用 UTC.date() 當「今天」。"""
    instant = datetime(2026, 4, 18, 17, 30, 0, tzinfo=UTC)
    assert instant.date() == date(2026, 4, 18)
    assert instant.astimezone(TPE_TZ).date() == date(2026, 4, 19)


@pytest.mark.unit
def test_to_tpe_datetime_given_naive_will_treat_as_utc() -> None:
    naive = datetime(2026, 6, 22, 12, 0, 0)
    tpe = to_tpe_datetime(naive)
    assert tpe is not None
    assert tpe.tzinfo == TPE_TZ
    assert tpe.hour == 20


@pytest.mark.unit
def test_to_tpe_calendar_date_given_utc_evening_will_return_next_tpe_day() -> None:
    instant = datetime(2026, 4, 18, 17, 30, tzinfo=UTC)
    assert to_tpe_calendar_date(instant) == date(2026, 4, 19)
