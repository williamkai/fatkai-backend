"""Coaching feature 專用常數。"""

from decimal import Decimal
from enum import StrEnum


class InvitationStatus(StrEnum):
    """邀請狀態（由欄位推導，不落資料庫）；判斷順序為 accepted → revoked → expired → pending。"""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REVOKED = "revoked"
    EXPIRED = "expired"


class RelationshipRole(StrEnum):
    """列出關係時，請求者站在哪一方。"""

    COACH = "coach"
    TRAINEE = "trainee"


class RelationshipState(StrEnum):
    """關係篩選：有效或已解除。"""

    ACTIVE = "active"
    ENDED = "ended"


INVITATION_TTL_DAYS = 7
INVITATION_MAX_PENDING = 20  # 單一教練同時待接受的邀請上限，避免無限建立邀請列
"""私人邀請連結的有效天數（D2）。"""

TOKEN_HASH_LENGTH = 64
"""SHA-256 hex 長度，對應 coaching_invitations.token_hash。"""

COACHING_CONSENT_VERSION = 1
"""目前的同意文案版本；文案內容變動時遞增，舊邀請仍保存發出當下的版本。"""

COACHING_CONSENT_ITEMS: dict[int, tuple[str, ...]] = {
    1: (
        "綁定後，教練可以查看你全部的訓練紀錄歷史，包含綁定之前已經建立的紀錄。",
        "教練看得到每筆訓練的標題與備註（note）。",
        "教練看不到你的體態紀錄、飲食紀錄與私人筆記。",
        "你或教練任何一方都可以隨時解除綁定；解除後教練無法再讀取你的資料，重新綁定需要新的邀請。",
    ),
}
"""各版本同意文案（不可變；新增版本只新增 key，不修改舊版本）。"""

INVALID_INVITATION_MESSAGE = "邀請連結無效"
"""未知、已撤銷、已過期、他人已使用一律回同一訊息，不洩漏狀態。"""


TRAINING_TITLE_MAX_LENGTH = 100
"""模板、計畫某天、特別安排的標題長度上限。"""

TRAINING_NOTE_MAX_LENGTH = 200
"""模板、計畫某天、特別安排與每組目標的備註長度上限（D4i）。"""

TRAINING_INTEGER_MAX = 2_147_483_647

TRAINING_WEIGHT_MAX_DIGITS = 8
TRAINING_WEIGHT_PLACES = 2
TRAINING_WEIGHT_MAX = Decimal("999999.99")
"""目標重量精度對齊 workout_sets.weight Numeric(8,2)。"""

TRAINING_RPE_MAX_DIGITS = 3
TRAINING_RPE_PLACES = 1
TRAINING_RPE_MIN = 1
TRAINING_RPE_MAX = 10
"""目標 RPE 精度對齊 workout_sets.rpe Numeric(3,1)；寫入量表 1–10。"""

WEEKDAY_MIN = 1
WEEKDAY_MAX = 7
"""週期計畫的星期以 ISO 編號：週一 = 1、週日 = 7（與 date.isoweekday() 一致）。"""

MY_TRAINING_MAX_RELATIONSHIPS = 100
"""學員 my-training 一次最多解析的有效關係數（關係數量不設上限，此為單次回應的保護上限）。"""
