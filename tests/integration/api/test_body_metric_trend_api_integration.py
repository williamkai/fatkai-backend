from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory, BodyMetricFactory

_URL = "/v1/body-metrics/trend"
_START = date(2026, 6, 1)
_DAYS = 30

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


def _params(**extra: str) -> dict[str, str]:
    end = _START + timedelta(days=_DAYS - 1)
    return {"start_date": _START.isoformat(), "end_date": end.isoformat(), **extra}


async def _seed_losing_series(factory: BodyMetricFactory, user_id: int) -> None:
    for i in range(_DAYS):
        await factory.create(
            user_id=user_id,
            record_date=_START + timedelta(days=i),
            weight=Decimal("80") - Decimal("0.1") * i,
        )


async def test_trend_given_user_without_body_metric_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_URL, params=_params(), headers=auth_headers(token))

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_trend_given_no_records_will_return_empty_analysis(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(_URL, params=_params(), headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data["daily"]) == _DAYS
    assert all(row["weight"] is None and row["trend"] is None for row in data["daily"])
    assert data["weekly"] == []
    assert data["current"]["trend_weight"] is None
    assert data["current"]["rate_class"] is None
    assert data["current"]["is_plateau"] is False
    assert data["goal"] is None


async def test_trend_given_steady_loss_will_return_positive_rate_and_goal_eta(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body_metric_factory: BodyMetricFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    await _seed_losing_series(body_metric_factory, credentials.user_id)

    response = await async_client.get(_URL, params=_params(target_weight_kg="70"), headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["current"]["rate_28d_kg_per_week"] == pytest.approx(0.7)
    assert data["current"]["rate_class"] == "moderate"
    assert data["current"]["is_plateau"] is False
    assert data["daily"][0]["low_confidence"] is True
    assert data["daily"][-1]["avg_7d"] is not None
    assert data["weekly"][0]["count"] >= 1
    assert data["goal"]["target"] == 70
    assert data["goal"]["reason"] is None
    assert data["goal"]["eta_earliest"] < data["goal"]["eta_latest"]


async def test_trend_given_other_users_records_will_not_include_them(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body_metric_factory: BodyMetricFactory,
) -> None:
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    viewer = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    await _seed_losing_series(body_metric_factory, owner.user_id)
    headers = auth_headers(await async_login(async_client, viewer))

    response = await async_client.get(_URL, params=_params(), headers=headers)

    assert response.status_code == 200
    assert response.json()["data"]["current"]["trend_weight"] is None


async def test_trend_given_end_before_start_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(
        _URL, params={"start_date": "2026-06-10", "end_date": "2026-06-01"}, headers=headers
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"start_date": "2026-06-01", "end_date": "2026-06-10", "target_weight_kg": "1e30"},
        {"start_date": "2026-06-01", "end_date": "2026-06-10", "target_weight_kg": "10000"},
        {"start_date": "0001-01-01", "end_date": "2026-06-10"},
        {"start_date": "2026-06-01", "end_date": "9999-12-31"},
    ],
)
async def test_trend_given_out_of_range_target_or_dates_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    params: dict[str, str],
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(_URL, params=params, headers=headers)

    assert response.status_code == 422


async def test_trend_given_target_with_extra_decimals_will_normalize_to_two_places(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body_metric_factory: BodyMetricFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    await _seed_losing_series(body_metric_factory, credentials.user_id)

    response = await async_client.get(_URL, params=_params(target_weight_kg="70.125"), headers=headers)

    assert response.status_code == 200
    # ROUND_HALF_UP：70.125 -> 70.13，goal.target 不再原樣回傳
    assert Decimal(str(response.json()["data"]["goal"]["target"])) == Decimal("70.13")


@pytest.mark.parametrize(
    ("profile_extra", "expected_reason"),
    [
        ({"goal_type": "cut", "calorie_offset": -500}, "goal_reached"),
        ({"goal_type": "maintain", "calorie_offset": 0}, "wrong_direction"),
    ],
)
async def test_trend_given_trend_below_profile_target_will_follow_goal_type(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body_metric_factory: BodyMetricFactory,
    profile_extra: dict[str, object],
    expected_reason: str,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    profile = await async_client.patch(
        "/v1/users/me",
        headers=headers,
        json={"gender": "M", "birthday": "1990-01-01", "target_weight_kg": 90, **profile_extra},
    )
    assert profile.status_code == 200
    await _seed_losing_series(body_metric_factory, credentials.user_id)

    response = await async_client.get(_URL, params=_params(), headers=headers)

    assert response.status_code == 200
    assert response.json()["data"]["goal"]["reason"] == expected_reason
