"""Life Calculator 的輸入 ID 邊界。"""

from typing import Annotated

from pydantic import Field

from app.features.life_calculator.constants import LIFE_CALCULATOR_INTEGER_MAX

LifeCalculatorRecordId = Annotated[int, Field(ge=1, le=LIFE_CALCULATOR_INTEGER_MAX)]
