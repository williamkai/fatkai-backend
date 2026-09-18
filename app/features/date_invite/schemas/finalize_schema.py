from __future__ import annotations

from datetime import date

from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import DateInviteTimePeriod


class FinalizeRequest(AutoSchema):
    """[定案請求] host 綜合所有訪客回覆後，決定最終地點與日期時段"""

    location_id: int = Field(..., description="定案的候選地點ID（date_invite_locations.id）")
    finalized_date: date = Field(..., description="定案的赴約日期")
    finalized_period: DateInviteTimePeriod = Field(..., description="定案的赴約時段")
