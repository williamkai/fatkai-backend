"""離線匯出體重趨勢「黃金資料」（輸入序列 + 後端實際輸出），供前端 PWA 本機運算比對。

前端在 PWA 本機優先模式會自己重算 `GET /v1/body-metrics/trend`（`weightTrendCompute.ts`），
後端是權威實作。每組案例包含輸入體重紀錄、查詢區間、目標體重，以及 `GetWeightTrendUseCase.execute`
的 JSON 輸出；前端測試逐筆比對，後端改規則或常數後前端才會知道自己落後了。

- 不需要資料庫或 Redis；以記憶體內假 Repository 直接呼叫 Use Case 的公開 `execute`。
- 亂數種子固定，後端規則沒變時重跑不會產生差異。
- 預設寫到 stdout；指定路徑時寫入該檔案。不依賴前端專案路徑，由使用者自行複製過去。

執行方式：make weight-trend-golden [out=/path/to/golden.json]
"""

import asyncio
import json
import random
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from app.features.health.repositories import BodyMetricLogRepository
from app.features.user.repositories import UserRepository
from app.use_cases.health.get_weight_trend import GetWeightTrendUseCase
from app.use_cases.health.schemas import WeightTrendParams

_BASE = date(2026, 6, 1)
_USER_ID = 1

Series = dict[date, str]

_Case = tuple[str, date, date, Series, str | None] | tuple[str, date, date, Series, str | None, str]


class _FakeBodyMetricRepo:
    def __init__(self, series: Series) -> None:
        self._series = series

    async def list_logs_in_range_asc(self, user_id: int, start: date, end: date) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(record_date=day, weight=Decimal(weight))
            for day, weight in sorted(self._series.items())
            if start <= day <= end
        ]


class _FakeUserRepo:
    def __init__(self, target: str | None, goal_type: str) -> None:
        self._target = target
        self._goal_type = goal_type

    async def get_with_profile_by_id(self, user_id: int) -> SimpleNamespace:
        if self._target is None:
            return SimpleNamespace(profile=None)
        profile = SimpleNamespace(target_weight_kg=Decimal(self._target), goal_type=self._goal_type)
        return SimpleNamespace(profile=profile)


async def _run_case(  # noqa: PLR0913
    name: str, start: date, end: date, series: Series, target: str | None, goal_type: str = "maintain"
) -> dict[str, Any]:
    use_case = GetWeightTrendUseCase(
        user_repo=cast(UserRepository, _FakeUserRepo(target, goal_type)),
        body_metric_repo=cast(BodyMetricLogRepository, _FakeBodyMetricRepo(series)),
    )
    result = await use_case.execute(
        user_id=_USER_ID,
        params=WeightTrendParams(start_date=start, end_date=end, target_weight_kg=None),
    )
    return {
        "name": name,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "target": target,
        "goal_type": goal_type,
        "records": [[day.isoformat(), weight] for day, weight in sorted(series.items())],
        "expected": result.model_dump(mode="json"),
    }


def _build_cases() -> list[_Case]:
    rng = random.Random(7)  # noqa: S311 - 固定種子的測資，非密碼學用途
    day = _BASE
    cases: list[_Case] = []

    def at(offset: int) -> date:
        return day + timedelta(days=offset)

    # 減重：含缺日與水分波動
    loss: Series = {}
    for i in range(120):
        if rng.random() < 0.25:
            continue
        loss[at(i)] = str(round(82 - 0.07 * i + rng.uniform(-0.9, 1.3), 2))
    cases.append(("loss_with_gaps", at(30), at(119), loss, "72"))

    # 增重目標
    gain: Series = {
        at(i): str(round(60 + 0.04 * i + rng.uniform(-0.3, 0.3), 2)) for i in range(60) if i % 2 == 0 or i > 40
    }
    cases.append(("gain_goal", at(0), at(59), gain, "66"))

    # 停滯
    plateau: Series = {at(i): str(round(70 + rng.uniform(-0.1, 0.1), 2)) for i in range(60)}
    cases.append(("plateau", at(10), at(59), plateau, "65"))

    # 資料不足
    sparse: Series = {at(i): str(70 - i * 0.1) for i in (0, 5, 9)}
    cases.append(("sparse", at(0), at(14), sparse, "65"))

    # 方向不符、無目標
    rising: Series = {at(i): str(round(70 + 0.1 * i, 2)) for i in range(35)}
    cases.append(("wrong_direction", at(0), at(34), rising, "65"))
    cases.append(("no_target", at(0), at(34), rising, None))

    # 已達標
    reached: Series = {at(i): "65" for i in range(30)}
    cases.append(("goal_reached", at(0), at(29), reached, "65"))

    # EWMA 第二步為 70.005，驗證 ROUND_HALF_UP 邊界
    boundary: Series = {at(0): "70", at(1): "70.05", at(2): "70.1", at(3): "69.95", at(4): "70.2"}
    cases.append(("half_boundary", at(0), at(6), boundary, "68"))

    # 越過目標視為達成：減脂（cut）趨勢低於目標、增肌（bulk）趨勢高於目標
    cut_overshoot: Series = {at(i): str(round(72 - 0.1 * i, 2)) for i in range(40)}
    cases.append(("cut_overshoot", at(0), at(39), cut_overshoot, "70", "cut"))
    bulk_overshoot: Series = {at(i): str(round(60 + 0.1 * i, 2)) for i in range(40)}
    cases.append(("bulk_overshoot", at(0), at(39), bulk_overshoot, "62", "bulk"))

    # 區間內沒有任何紀錄
    cases.append(("empty", at(0), at(6), {}, "68"))
    return cases


async def _build_golden() -> list[dict[str, Any]]:
    return [await _run_case(*case) for case in _build_cases()]


def main(argv: list[str]) -> None:
    text = json.dumps(asyncio.run(_build_golden()), ensure_ascii=False, indent=1)
    if len(argv) > 1:
        Path(argv[1]).write_text(text + "\n", encoding="utf-8")
        return
    sys.stdout.write(text + "\n")


if __name__ == "__main__":
    main(sys.argv)
