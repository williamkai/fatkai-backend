from datetime import date


def validate_date_range_order(start_date: date | None, end_date: date | None) -> None:
    """若起訖日皆存在，結束日不得早於起始日。"""
    if start_date is not None and end_date is not None and end_date < start_date:
        raise ValueError("end_date 不可早於 start_date")
