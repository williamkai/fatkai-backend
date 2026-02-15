from datetime import datetime
from zoneinfo import ZoneInfo  # Python 3.9+ 內建，超好用

# 定義時區常數 (這樣之後如果要改時區，改這裡就好)
UTC_TZ = ZoneInfo("UTC")
TPE_TZ = ZoneInfo("Asia/Taipei")


def now_utc() -> datetime:
    """
    取得當前 UTC 時間 (帶有時區資訊)
    ✅ 建議所有資料庫寫入、邏輯判斷都用這個
    """
    return datetime.now(UTC_TZ)


def to_tpe_datetime(dt: datetime | None) -> datetime | None:
    """
    將時間物件轉換為 台北時間物件 (不轉字串，方便做日期運算)
    """
    if dt is None:
        return None

    # 如果傳進來的時間沒有時區 (Naive)，預設當作 UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC_TZ)

    return dt.astimezone(TPE_TZ)


def to_tpe_str(dt: datetime | None, fmt: str = "%Y-%m-%d %H:%M:%S") -> str | None:
    """
    將時間轉為 台北時間字串
    ✅ 建議 API 回傳給前端顯示時用這個
    """
    tpe_dt = to_tpe_datetime(dt)
    if tpe_dt:
        return tpe_dt.strftime(fmt)
    return None
