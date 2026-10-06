from datetime import date
from typing import Annotated

from pydantic import Field

# 查詢參數可接受的曆日範圍：超出會讓 timedelta 運算溢位（OverflowError → 500），在入口以 422 擋下
SUPPORTED_DATE_MIN = date(2000, 1, 1)
SUPPORTED_DATE_MAX = date(2100, 12, 31)
SupportedDate = Annotated[date, Field(ge=SUPPORTED_DATE_MIN, le=SUPPORTED_DATE_MAX)]


def validate_date_range_order(start_date: date | None, end_date: date | None) -> None:
    """若起訖日皆存在，結束日不得早於起始日。"""
    if start_date is not None and end_date is not None and end_date < start_date:
        raise ValueError("end_date 不可早於 start_date")
