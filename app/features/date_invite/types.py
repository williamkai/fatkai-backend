from datetime import datetime
from typing import Any, TypedDict


class GuestResponsePayload(TypedDict):
    """訪客回覆寫入 DateInviteResponse 的固定欄位；不參與或不同意時 selected_* 為 None（S-005）。"""

    selected_location_id: int | None
    selected_time_slots: list[dict[str, Any]] | None
    message: str | None
    submitted_at: datetime
