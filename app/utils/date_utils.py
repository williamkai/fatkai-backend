"""專案時區與日期工具（單一入口）。

決策表：
- Instant（timestamptz 寫入、JWT、軟刪除）→ now_utc()
- Calendar（record_date、target_date、預設「今天」、算年齡）→ today_tpe()
- Instant 對應的台北曆日 → to_tpe_calendar_date(dt)
- 台北月份邊界（finance dashboard）→ now_tpe()
- API 顯示字串 → to_tpe_str()（傳輸邊界，非業務計算）
- SQL GROUP BY 用曆日 → sql_local_date.timestamptz_to_tpe_calendar_date()
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

UTC_TZ = ZoneInfo("UTC")
TPE_TZ = ZoneInfo("Asia/Taipei")


def now_utc() -> datetime:
    """取得當前 UTC 時間（aware）。用於 DB timestamptz 寫入、JWT exp、軟刪除。"""
    return datetime.now(UTC_TZ)


def now_tpe() -> datetime:
    """取得當前台北時間（aware）。用於 finance 月份邊界等台北鐘面運算。"""
    return datetime.now(TPE_TZ)


def today_tpe() -> date:
    """使用者曆日「今天」（台北）。用於 record_date 預設、年齡計算、預算週期。"""
    return now_tpe().date()


def to_tpe_calendar_date(dt: datetime) -> date:
    """將時間點換算為台北曆日；無時區值比照 to_tpe_datetime 視為 UTC。"""
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC_TZ)
    return aware.astimezone(TPE_TZ).date()


def to_tpe_datetime(dt: datetime | None) -> datetime | None:
    """將時間物件轉換為台北時間物件（不轉字串，方便做日期運算）。"""
    if dt is None:
        return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC_TZ)

    return dt.astimezone(TPE_TZ)


def to_tpe_str(dt: datetime | None, fmt: str = "%Y-%m-%d %H:%M:%S") -> str | None:
    """將時間轉為台北時間字串（API 顯示邊界）。"""
    tpe_dt = to_tpe_datetime(dt)
    if tpe_dt:
        return tpe_dt.strftime(fmt)
    return None
