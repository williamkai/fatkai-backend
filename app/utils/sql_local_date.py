"""
PostgreSQL：將 timestamptz 依固定 IANA 時區換算鐘面後取曆日（與 date_utils.TPE_TZ 一致）。
避免連線 TimeZone=UTC 時 cast(ts, Date) 與使用者台北曆日不一致。
"""

from datetime import date, datetime

from sqlalchemy import Date, cast, func
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql import ColumnElement

from app.utils.date_utils import TPE_TZ


def timestamptz_to_tpe_calendar_date(
    column: ColumnElement[datetime] | InstrumentedAttribute[datetime],
) -> ColumnElement[date]:
    """timestamptz 欄位 → 台北曆日（date），供 WHERE / GROUP BY。"""
    return cast(func.timezone(TPE_TZ.key, column), Date)
