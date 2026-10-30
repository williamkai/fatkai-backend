import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, time, timedelta
from typing import Any

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError, NotFoundError
from app.database.postgres import AsyncSessionLocal
from app.database.redis import redis_manager
from app.features.date_invite.models import DateInvite, DateInviteGuest, DateInviteLocation, DateInviteResponse
from app.features.date_invite.repositories import (
    DateInviteGuestRepository,
    DateInviteLocationRepository,
    DateInviteRepository,
    DateInviteResponseRepository,
    DateLocationRepository,
)
from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit, GuestRsvpRequest
from app.features.date_invite.services import date_invite_guest_service as guest_service_module
from app.features.date_invite.services.date_invite_guest_service import DateInviteGuestService
from app.features.date_invite.services.date_invite_service import DateInviteService
from app.features.date_invite.use_cases import finalize_date_invite_use_case as finalize_use_case_module
from app.features.user.models import User
from app.shared.constants import DISABLED_MODULES_KEY, DateInviteGuestStatus, ModuleCode
from app.utils.date_utils import TPE_TZ, now_utc, today_tpe
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, DateInviteFactory

_BASE = "/v1/date-invites"
pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize("finalized", [False, True], ids=["open", "finalized"])
async def test_guest_access_given_deleted_invite_will_reject_all_tokens_and_preserve_history(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    finalized: bool,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    other_guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    active = await _create_invite(async_client, headers)
    active_guest = _data(await async_client.post(f"{_BASE}/{active['id']}/guests", headers=headers, json={}))
    _data(
        await async_client.post(
            f"{_BASE}/guest/response",
            headers=_guest_headers(guest["token"]),
            json={"attending": False, "message": "保留的回覆"},
        )
    )
    if finalized:
        _data(
            await async_client.post(
                f"{_BASE}/{invite['id']}/finalize",
                headers=headers,
                json={
                    "location_id": invite["locations"][0]["id"],
                    "finalized_date": (today_tpe() + timedelta(days=2)).isoformat(),
                    "finalized_period": "afternoon",
                },
            )
        )
    before = await _snapshot(transactional_session_factory, invite["id"])
    deleted = await async_client.delete(f"{_BASE}/{invite['id']}", headers=headers)
    assert deleted.status_code == 200 and deleted.json()["data"] is True
    for token in (guest["token"], other_guest["token"]):
        await _assert_invalid_token(async_client, token)
    assert await _snapshot(transactional_session_factory, invite["id"]) == before
    async with transactional_session_factory() as session:
        assert await session.scalar(select(DateInvite.deleted_at).where(DateInvite.id == invite["id"])) is not None
    assert (await async_client.get(f"{_BASE}/{invite['id']}", headers=headers)).status_code == 404
    active_headers = _guest_headers(active_guest["token"])
    assert (await async_client.get(f"{_BASE}/guest/view", headers=active_headers)).status_code == 200
    assert (
        await async_client.post(
            f"{_BASE}/guest/response", headers=_guest_headers(active_guest["token"]), json={"attending": False}
        )
    ).status_code == 200


async def _create_invite(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    location = _data(await client.post(f"{_BASE}/locations/", headers=headers, json={"name": "測試地點"}))
    start = now_utc() + timedelta(days=1)
    return _data(
        await client.post(
            f"{_BASE}/",
            headers=headers,
            json={
                "title": "刪除連結回歸測試",
                "available_start_at": start.isoformat(),
                "available_end_at": (start + timedelta(days=5)).isoformat(),
                "expires_at": (start + timedelta(days=4)).isoformat(),
                "locations": [{"location_id": location["id"]}],
            },
        )
    )


def _guest_headers(token: str) -> dict[str, str]:
    return {"X-Guest-Token": token}


async def _assert_invalid_token(client: AsyncClient, token: str) -> None:
    headers = _guest_headers(token)
    responses = [
        await client.get(f"{_BASE}/guest/view", headers=headers),
        await client.post(f"{_BASE}/guest/response", headers=headers, json={"attending": False, "message": "不可寫入"}),
        await client.post(f"{_BASE}/guest/rsvp", headers=headers, json={"attending": True}),
    ]
    for response in responses:
        assert response.status_code == 404, response.text
        assert response.json()["message"] == "邀請連結無效"
        assert response.json()["data"] is None


async def _snapshot(factory: AsyncSessionFactory, invite_id: int) -> list[tuple[Any, ...]]:
    async with factory() as session:
        result = await session.execute(
            select(
                DateInviteGuest.id,
                DateInviteGuest.token,
                DateInviteGuest.status,
                DateInviteGuest.updated_at,
                DateInviteResponse.id,
                DateInviteResponse.message,
                DateInviteResponse.submitted_at,
                DateInviteResponse.selected_location_id,
                DateInviteResponse.selected_time_slots,
            )
            .outerjoin(DateInviteResponse, DateInviteResponse.guest_id == DateInviteGuest.id)
            .where(DateInviteGuest.invite_id == invite_id)
            .order_by(DateInviteGuest.id)
        )
        return [tuple(row) for row in result]


def _data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_full_lifecycle_given_invite_response_finalize_and_rsvp_will_persist_expected_states(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """host 建立邀請 → 3 位 guest 各自回覆（含日期邊界拒絕）→ host 定案 → guest 再操作 rsvp 的完整流程。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    invite_location_id = invite["locations"][0]["id"]
    target_date = today_tpe() + timedelta(days=2)

    guest_match = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    guest_withdraw = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    guest_unmatched = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))

    # 日期邊界：候選時段必須落在 available_start_at／available_end_at 之內，違反時整筆回覆不寫入。
    out_of_range = await async_client.post(
        f"{_BASE}/guest/response",
        headers=_guest_headers(guest_unmatched["token"]),
        json={
            "attending": True,
            "selected_location_id": invite_location_id,
            "selected_time_slots": [{"date": "2099-01-01", "period": "morning"}],
        },
    )
    assert out_of_range.status_code == 400, out_of_range.text
    assert "不在可赴約區間內" in out_of_range.json()["message"]

    # guest_match：回覆的地點與時段之後會與 host 定案結果完全吻合。
    matched = _data(
        await async_client.post(
            f"{_BASE}/guest/response",
            headers=_guest_headers(guest_match["token"]),
            json={
                "attending": True,
                "selected_location_id": invite_location_id,
                "selected_time_slots": [{"date": target_date.isoformat(), "period": "afternoon"}],
                "message": "這個時段可以",
            },
        )
    )
    assert matched["view"] == "form"
    assert matched["selected_location_id"] == invite_location_id

    # guest_withdraw：直接表示不克前往。
    withdrawn = _data(
        await async_client.post(
            f"{_BASE}/guest/response",
            headers=_guest_headers(guest_withdraw["token"]),
            json={"attending": False, "message": "這週比較忙"},
        )
    )
    assert withdrawn["view"] == "withdrawn"
    assert withdrawn["selected_location_id"] is None

    # 定案前：host 檢視名單應同步反映三位訪客各自的狀態與回覆內容；日期邊界被拒的 guest_unmatched 仍是 pending。
    before_finalize = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
    guests_by_id = {g["id"]: g for g in before_finalize["guests"]}
    assert guests_by_id[guest_match["id"]]["status"] == "responded"
    assert guests_by_id[guest_withdraw["id"]]["status"] == "withdrawn"
    assert guests_by_id[guest_unmatched["id"]]["status"] == "pending"
    assert guests_by_id[guest_unmatched["id"]]["response"] is None

    # host 定案：地點與時段與 guest_match 的回覆吻合，應自動確認 guest_match；其餘不動。
    finalized = _data(
        await async_client.post(
            f"{_BASE}/{invite['id']}/finalize",
            headers=headers,
            json={
                "location_id": invite_location_id,
                "finalized_date": target_date.isoformat(),
                "finalized_period": "afternoon",
            },
        )
    )
    assert finalized["status"] == "finalized"
    finalized_guests = {g["id"]: g["status"] for g in finalized["guests"]}
    assert finalized_guests[guest_match["id"]] == "confirmed"
    assert finalized_guests[guest_withdraw["id"]] == "withdrawn"
    assert finalized_guests[guest_unmatched["id"]] == "pending"

    # 定案後改用 response 端點應被拒絕，訊息指向改用 rsvp。
    rejected = await async_client.post(
        f"{_BASE}/guest/response",
        headers=_guest_headers(guest_match["token"]),
        json={"attending": False, "message": "改用 response 應被拒絕"},
    )
    assert rejected.status_code == 400, rejected.text
    assert "請改用確認出席功能" in rejected.json()["message"]

    # guest_match 定案後畫面應顯示已確認；guest_unmatched（未曾選中定案方案）畫面應顯示待確認 RSVP。
    match_view = _data(await async_client.get(f"{_BASE}/guest/view", headers=_guest_headers(guest_match["token"])))
    assert match_view["view"] == "finalized_confirmed"
    unmatched_view = _data(
        await async_client.get(f"{_BASE}/guest/view", headers=_guest_headers(guest_unmatched["token"]))
    )
    assert unmatched_view["view"] == "finalized_rsvp"

    # RSVP 與原本的 response 選擇無關：guest_match 事後改變心意撤回；guest_unmatched 直接確認出席。
    match_rsvp = _data(
        await async_client.post(
            f"{_BASE}/guest/rsvp", headers=_guest_headers(guest_match["token"]), json={"attending": False}
        )
    )
    assert match_rsvp["view"] == "withdrawn"
    unmatched_rsvp = _data(
        await async_client.post(
            f"{_BASE}/guest/rsvp", headers=_guest_headers(guest_unmatched["token"]), json={"attending": True}
        )
    )
    assert unmatched_rsvp["view"] == "finalized_confirmed"

    async with transactional_session_factory() as session:
        rows = {
            row.id: row.status
            for row in (
                await session.execute(select(DateInviteGuest).where(DateInviteGuest.invite_id == invite["id"]))
            ).scalars()
        }
    assert rows[guest_match["id"]] == DateInviteGuestStatus.WITHDRAWN.value
    assert rows[guest_withdraw["id"]] == DateInviteGuestStatus.WITHDRAWN.value
    assert rows[guest_unmatched["id"]] == DateInviteGuestStatus.CONFIRMED.value


async def test_guest_response_given_expired_invite_will_reject_and_show_expired_view(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    date_invite_factory: DateInviteFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))

    # InviteCreate 要求 expires_at 必須晚於建立當下，過期情境改由 factory 直接覆寫已建立的資料列。
    await date_invite_factory.age_expiry(invite_id=invite["id"], expires_at=now_utc() - timedelta(hours=1))

    view = _data(await async_client.get(f"{_BASE}/guest/view", headers=_guest_headers(guest["token"])))
    assert view["view"] == "expired"

    rejected = await async_client.post(
        f"{_BASE}/guest/response",
        headers=_guest_headers(guest["token"]),
        json={"attending": False, "message": "已過期不可送出"},
    )
    assert rejected.status_code == 400, rejected.text
    assert "邀請已過期" in rejected.json()["message"]


async def test_guest_rsvp_given_invite_not_yet_finalized_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))

    rejected = await async_client.post(
        f"{_BASE}/guest/rsvp", headers=_guest_headers(guest["token"]), json={"attending": True}
    )
    assert rejected.status_code == 400, rejected.text
    assert "此邀請尚未定案" in rejected.json()["message"]


async def test_guest_response_and_finalize_given_tpe_midnight_bounds_will_use_tpe_calendar_date(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    location = _data(await async_client.post(f"{_BASE}/locations/", headers=headers, json={"name": "台北午夜地點"}))
    target_date = today_tpe() + timedelta(days=2)
    start = datetime.combine(target_date, time(0, 30), tzinfo=TPE_TZ)
    end = datetime.combine(target_date, time(7, 30), tzinfo=TPE_TZ)
    invite = _data(
        await async_client.post(
            f"{_BASE}/",
            headers=headers,
            json={
                "title": "台北曆日邊界",
                "available_start_at": start.isoformat(),
                "available_end_at": end.isoformat(),
                "expires_at": (now_utc() + timedelta(days=1)).isoformat(),
                "locations": [{"location_id": location["id"]}],
            },
        )
    )
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    selected_location_id = invite["locations"][0]["id"]
    response = await async_client.post(
        f"{_BASE}/guest/response",
        headers=_guest_headers(guest["token"]),
        json={
            "attending": True,
            "selected_location_id": selected_location_id,
            "selected_time_slots": [{"date": target_date.isoformat(), "period": "afternoon"}],
        },
    )
    assert response.status_code == 200, response.text
    finalized = await async_client.post(
        f"{_BASE}/{invite['id']}/finalize",
        headers=headers,
        json={
            "location_id": selected_location_id,
            "finalized_date": target_date.isoformat(),
            "finalized_period": "afternoon",
        },
    )
    assert finalized.status_code == 200, finalized.text
    assert _data(finalized)["guests"][0]["status"] == "confirmed"


async def test_update_invite_given_end_before_existing_start_will_reject_without_mutation(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    invalid_end = datetime.fromisoformat(invite["available_start_at"]) - timedelta(hours=1)

    response = await async_client.patch(
        f"{_BASE}/{invite['id']}",
        headers=headers,
        json={"available_end_at": invalid_end.isoformat()},
    )
    assert response.status_code == 400, response.text
    current = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
    assert current["available_start_at"] == invite["available_start_at"]
    assert current["available_end_at"] == invite["available_end_at"]


async def test_create_invite_given_timezone_naive_expiry_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    location = _data(await async_client.post(f"{_BASE}/locations/", headers=headers, json={"name": "無時區地點"}))
    start = now_utc() + timedelta(days=1)
    response = await async_client.post(
        f"{_BASE}/",
        headers=headers,
        json={
            "title": "無時區到期時間",
            "available_start_at": start.isoformat(),
            "available_end_at": (start + timedelta(days=1)).isoformat(),
            "expires_at": (start + timedelta(hours=1)).replace(tzinfo=None).isoformat(),
            "locations": [{"location_id": location["id"]}],
        },
    )
    assert response.status_code == 422, response.text


async def test_update_invite_given_timezone_naive_end_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    end = datetime.fromisoformat(invite["available_end_at"]).replace(tzinfo=None)

    response = await async_client.patch(
        f"{_BASE}/{invite['id']}", headers=headers, json={"available_end_at": end.isoformat()}
    )
    assert response.status_code == 422, response.text


@pytest_asyncio.fixture(loop_scope="session", params=["response", "rsvp"])
async def committed_invite(
    transactional_app: FastAPI,
    request: pytest.FixtureRequest,
) -> AsyncIterator[tuple[int, int, str, str]]:
    # 獨立連線看不到 harness 的未提交資料；此案例由 API 真正提交，最後按 User 清除。
    credentials = await ApiUserFactory(AsyncSessionLocal).create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    try:
        async with AsyncClient(transport=ASGITransport(app=transactional_app), base_url="http://test") as client:
            headers = auth_headers(await async_login(client, credentials))
            invite = await _create_invite(client, headers)
            guest = _data(await client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
            if request.param == "rsvp":
                _data(
                    await client.post(
                        f"{_BASE}/{invite['id']}/finalize",
                        headers=headers,
                        json={
                            "location_id": invite["locations"][0]["id"],
                            "finalized_date": (today_tpe() + timedelta(days=2)).isoformat(),
                            "finalized_period": "afternoon",
                        },
                    )
                )
            yield credentials.user_id, invite["id"], guest["token"], request.param
    finally:
        async with AsyncSessionLocal.begin() as session:
            await session.execute(delete(User).where(User.id == credentials.user_id))


async def test_guest_write_given_delete_holds_lock_will_wait_then_reject(
    committed_invite: tuple[int, int, str, str],
) -> None:
    owner_id, invite_id, token, action = committed_invite
    async with AsyncSessionLocal() as host, AsyncSessionLocal() as guest:
        await DateInviteRepository(host).get_by_host_and_id_for_update(owner_id, invite_id)
        guest_pid = await guest.scalar(select(func.pg_backend_pid()))
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(_rejected_write(guest, token, action))
            await _wait_until_blocked(guest_pid)
            assert not pending.done()
            assert await _host_service(host).delete_invite(owner_id, invite_id)
        assert pending.result() == "邀請連結無效"
    await _assert_persisted_status(token, DateInviteGuestStatus.PENDING.value, has_response=False)


async def test_delete_given_guest_holds_lock_will_wait_until_write_commits(
    committed_invite: tuple[int, int, str, str],
) -> None:
    owner_id, invite_id, token, action = committed_invite
    async with AsyncSessionLocal() as host, AsyncSessionLocal() as guest:
        assert await DateInviteGuestRepository(guest).get_by_token(token, for_update=True) is not None
        host_pid = await host.scalar(select(func.pg_backend_pid()))
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(_host_service(host).delete_invite(owner_id, invite_id))
            await _wait_until_blocked(host_pid)
            assert not pending.done()
            await _write(guest, token, action)
        assert pending.result() is True
    status = DateInviteGuestStatus.CONFIRMED if action == "rsvp" else DateInviteGuestStatus.WITHDRAWN
    await _assert_persisted_status(token, status.value, has_response=action == "response")
    async with AsyncSessionLocal() as session:
        with pytest.raises(NotFoundError, match="邀請連結無效"):
            await _guest_service(session).get_view(token)


async def _wait_until_blocked(pid: int | None) -> None:
    assert pid is not None
    async with asyncio.timeout(5), AsyncSessionLocal() as observer:
        while not await observer.scalar(select(func.pg_blocking_pids(pid))):
            await asyncio.sleep(0.01)


async def _write(session: AsyncSession, token: str, action: str) -> None:
    service = _guest_service(session)
    if action == "rsvp":
        await service.rsvp(token, GuestRsvpRequest(attending=True))
    else:
        await service.submit_response(
            token, GuestResponseSubmit(attending=False, selected_location_id=None, message="先完成的回覆")
        )


async def _rejected_write(session: AsyncSession, token: str, action: str) -> str:
    with pytest.raises(NotFoundError) as error:
        await _write(session, token, action)
    await session.rollback()
    return error.value.message


async def _assert_persisted_status(token: str, status: str, *, has_response: bool) -> None:
    async with AsyncSessionLocal() as session:
        row = (
            await session.execute(
                select(DateInviteGuest.status, DateInvite.deleted_at, DateInviteResponse.message)
                .join(DateInviteGuest.invite)
                .outerjoin(DateInviteResponse, DateInviteResponse.guest_id == DateInviteGuest.id)
                .where(DateInviteGuest.token == token)
            )
        ).one()
        assert row.status == status
        assert row.deleted_at is not None
        assert row.message == ("先完成的回覆" if has_response else None)


def _guest_service(session: AsyncSession) -> DateInviteGuestService:
    return DateInviteGuestService(
        session,
        DateInviteGuestRepository(session),
        DateInviteLocationRepository(session),
        DateInviteResponseRepository(session),
    )


def _host_service(session: AsyncSession) -> DateInviteService:
    return DateInviteService(
        session,
        DateInviteRepository(session),
        DateInviteLocationRepository(session),
        DateLocationRepository(session),
        DateInviteGuestRepository(session),
        DateInviteResponseRepository(session),
    )


async def test_guest_access_given_token_in_url_path_or_missing_header_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """token 不可再放進 URL path；缺少 X-Guest-Token header 回 422，舊路徑不存在。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))

    assert (await async_client.get(f"{_BASE}/guest/view")).status_code == 422
    assert (await async_client.get(f"{_BASE}/guest/{guest['token']}")).status_code == 404
    assert (await async_client.get(f"{_BASE}/guest/view", headers=_guest_headers(guest["token"]))).status_code == 200


async def test_finalized_invite_given_location_edited_after_finalize_will_keep_snapshot_for_host_and_guest(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """定案後修改地點庫項目，已定案邀請的定案地點（Host 詳情與 Guest 畫面）仍顯示定案當下的資料。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    link = invite["locations"][0]
    finalize_date = (now_utc() + timedelta(days=2)).date()

    _data(
        await async_client.post(
            f"{_BASE}/{invite['id']}/finalize",
            headers=headers,
            json={
                "location_id": link["id"],
                "finalized_date": finalize_date.isoformat(),
                "finalized_period": "evening",
            },
        )
    )
    _data(
        await async_client.patch(
            f"{_BASE}/locations/{link['location']['id']}", headers=headers, json={"name": "定案後才改的名稱"}
        )
    )

    detail = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
    guest_view = _data(await async_client.get(f"{_BASE}/guest/view", headers=_guest_headers(guest["token"])))

    assert detail["locations"][0]["location"]["name"] == "測試地點"
    assert guest_view["finalized_location"]["name"] == "測試地點"


async def test_host_endpoints_given_second_host_will_return_404_and_leave_first_hosts_invite_untouched(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """第二位 Host 經 HTTP 操作第一位 Host 的邀請，全部回 404（與不存在相同）且資料不變。"""
    owner = auth_headers(
        await async_login(async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE})))
    )
    intruder = auth_headers(
        await async_login(async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE})))
    )
    invite = await _create_invite(async_client, owner)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=owner, json={}))
    link = invite["locations"][0]
    target = f"{_BASE}/{invite['id']}"
    finalize_body = {
        "location_id": link["id"],
        "finalized_date": (now_utc() + timedelta(days=2)).date().isoformat(),
        "finalized_period": "evening",
    }

    responses = [
        await async_client.get(target, headers=intruder),
        await async_client.patch(target, headers=intruder, json={"title": "被改掉"}),
        await async_client.patch(
            f"{target}/locations",
            headers=intruder,
            json={"locations": [{"invite_location_id": link["id"], "custom_message": "被改掉"}]},
        ),
        await async_client.post(f"{target}/guests", headers=intruder, json={}),
        await async_client.delete(f"{target}/guests/{guest['id']}", headers=intruder),
        await async_client.post(f"{target}/finalize", headers=intruder, json=finalize_body),
        await async_client.delete(target, headers=intruder),
    ]

    assert [r.status_code for r in responses] == [404] * len(responses)
    detail = _data(await async_client.get(target, headers=owner))
    assert detail["title"] == invite["title"]
    assert detail["status"] == "open"
    assert [g["id"] for g in detail["guests"]] == [guest["id"]]
    assert detail["locations"][0]["custom_message"] is None


async def test_location_library_given_second_host_will_not_list_update_or_delete_first_hosts_location(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """地點庫也有 owner scope——第二位 Host 列不到、改不了、刪不掉第一位 Host 的地點。"""
    modules = frozenset({ModuleCode.DATE_INVITE})
    owner = auth_headers(await async_login(async_client, await api_user_factory.create(module_codes=modules)))
    intruder = auth_headers(await async_login(async_client, await api_user_factory.create(module_codes=modules)))
    location = _data(await async_client.post(f"{_BASE}/locations/", headers=owner, json={"name": "私人地點"}))
    target = f"{_BASE}/locations/{location['id']}"

    listed = await async_client.get(f"{_BASE}/locations/", headers=intruder)
    patched = await async_client.patch(target, headers=intruder, json={"name": "被改掉"})
    deleted = await async_client.delete(target, headers=intruder)

    assert [row["id"] for row in _data(listed)["items"]] == []
    assert (patched.status_code, deleted.status_code) == (404, 404)
    owner_list = _data(await async_client.get(f"{_BASE}/locations/", headers=owner))
    assert [(row["id"], row["name"]) for row in owner_list["items"]] == [(location["id"], "私人地點")]


async def test_finalize_given_failure_after_writes_will_roll_back_and_keep_invite_open(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """定案寫入（地點標記、任務狀態）都 flush 後才失敗，整筆回滾，任務仍是 open 且沒有定案地點。"""
    headers = auth_headers(
        await async_login(async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE})))
    )
    invite = await _create_invite(async_client, headers)
    link = invite["locations"][0]

    def failing_read(*_args: object, **_kwargs: object) -> None:
        raise DatabaseError()

    monkeypatch.setattr(finalize_use_case_module.InviteRead, "model_validate", failing_read)
    failed = await async_client.post(
        f"{_BASE}/{invite['id']}/finalize",
        headers=headers,
        json={
            "location_id": link["id"],
            "finalized_date": (now_utc() + timedelta(days=2)).date().isoformat(),
            "finalized_period": "evening",
        },
    )
    monkeypatch.undo()

    detail = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
    assert failed.status_code == 500
    assert detail["status"] == "open"
    assert detail["finalized_date"] is None
    assert all(not loc["is_finalized"] for loc in detail["locations"])


async def test_guest_response_given_failure_after_upsert_will_roll_back_response_and_guest_status(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guest 回覆的 upsert 已 flush、更新 Guest 狀態時失敗，回覆一併回滾，Guest 仍是 pending。"""
    headers = auth_headers(
        await async_login(async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE})))
    )
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))

    async def failing_update(*_args: object, **_kwargs: object) -> None:
        raise DatabaseError()

    monkeypatch.setattr(DateInviteGuestRepository, "update_instance", failing_update)
    failed = await async_client.post(
        f"{_BASE}/guest/response",
        headers=_guest_headers(guest["token"]),
        json={"attending": False, "message": "不會留下來"},
    )
    monkeypatch.undo()

    detail = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
    assert failed.status_code == 500
    assert detail["guests"][0]["status"] == "pending"
    assert detail["guests"][0]["response"] is None


async def _finalize_for_image_test(
    client: AsyncClient,
    headers: dict[str, str],
    invite: dict[str, Any],
) -> dict[str, Any]:
    return _data(
        await client.post(
            f"{_BASE}/{invite['id']}/finalize",
            headers=headers,
            json={
                "location_id": invite["locations"][0]["id"],
                "finalized_date": (today_tpe() + timedelta(days=2)).isoformat(),
                "finalized_period": "afternoon",
            },
        )
    )


async def _guest_requests(client: AsyncClient, token: str) -> list[Response]:
    headers = _guest_headers(token)
    return [
        await client.get(f"{_BASE}/guest/view", headers=headers),
        await client.post(f"{_BASE}/guest/response", headers=headers, json={"attending": False}),
        await client.post(f"{_BASE}/guest/rsvp", headers=headers, json={"attending": True}),
    ]


@pytest.mark.parametrize("days_after", [30, 31])
async def test_guest_access_given_finalized_expiry_boundary_will_limit_only_guest_tokens(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    monkeypatch: pytest.MonkeyPatch,
    days_after: int,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    await _finalize_for_image_test(async_client, headers, invite)
    before = await _snapshot(transactional_session_factory, invite["id"])
    guest_today = today_tpe() + timedelta(days=2 + days_after)
    monkeypatch.setattr(guest_service_module, "today_tpe", lambda: guest_today)

    responses = await _guest_requests(async_client, guest["token"])

    if days_after == 30:
        assert [response.status_code for response in responses] == [200, 400, 400]
        assert responses[0].json()["data"]["view"] == "trip_recap"
    else:
        for response in responses:
            assert response.status_code == 404, response.text
            assert response.json()["code"] == "RES_NOT_FOUND"
            assert response.json()["message"] == "邀請連結無效"
            assert response.json()["data"] is None
    assert await _snapshot(transactional_session_factory, invite["id"]) == before
    assert (await async_client.get(f"{_BASE}/{invite['id']}", headers=headers)).status_code == 200


@pytest.mark.parametrize("finalized", [False, True])
@pytest.mark.parametrize("blocked_by", ["inactive_host", "disabled_module"])
async def test_guest_entry_points_given_host_or_module_unavailable_will_reject_without_writing(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    finalized: bool,
    blocked_by: str,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    if finalized:
        await _finalize_for_image_test(async_client, headers, invite)
    before = await _snapshot(transactional_session_factory, invite["id"])
    if blocked_by == "inactive_host":
        await api_user_factory.set_active(credentials.user_id, is_active=False)
        expected_status, expected_code = 401, "AUTH_FAILED"
    else:
        async with redis_manager.get_client() as redis:
            await redis.sadd(DISABLED_MODULES_KEY, ModuleCode.DATE_INVITE.value)
        expected_status, expected_code = 503, "MODULE_UNAVAILABLE"

    for response in await _guest_requests(async_client, guest["token"]):
        assert response.status_code == expected_status, response.text
        assert response.json()["code"] == expected_code
        assert response.json()["data"] is None
    assert await _snapshot(transactional_session_factory, invite["id"]) == before


@pytest.mark.parametrize("state", ["open", "finalized", "deleted"])
async def test_delete_location_given_referencing_invite_state_will_conflict_only_for_open(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    state: str,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    if state == "finalized":
        await _finalize_for_image_test(async_client, headers, invite)
    elif state == "deleted":
        _data(await async_client.delete(f"{_BASE}/{invite['id']}", headers=headers))
    location_id = invite["locations"][0]["location"]["id"]

    response = await async_client.delete(f"{_BASE}/locations/{location_id}", headers=headers)

    if state == "open":
        assert response.status_code == 409, response.text
        assert response.json()["code"] == "RES_CONFLICT"
        assert response.json()["data"] == {"invites": [{"id": invite["id"], "title": invite["title"]}]}
        listed = _data(await async_client.get(f"{_BASE}/locations/", headers=headers))
        assert [item["id"] for item in listed["items"]] == [location_id]
    else:
        assert _data(response) is True
        listed = _data(await async_client.get(f"{_BASE}/locations/", headers=headers))
        assert listed["items"] == []
        if state == "finalized":
            detail = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
            assert detail["locations"][0]["location"]["name"] == "測試地點"


@pytest.mark.parametrize("legacy", [False, True])
async def test_patch_finalized_location_given_owner_will_update_snapshot_for_host_and_guest_only(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    legacy: bool,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    guest = _data(await async_client.post(f"{_BASE}/{invite['id']}/guests", headers=headers, json={}))
    finalized = await _finalize_for_image_test(async_client, headers, invite)
    original = finalized["locations"][0]["location"]
    location_id = original["id"]
    image = "https://example.com/fixed.jpg"
    # 保持 arrange savepoint 開啟，讓 HTTP 使用同一外層交易；test body 不直接 commit。
    async with transactional_session_factory() as session:
        if legacy:
            await session.execute(
                update(DateInviteLocation)
                .where(
                    DateInviteLocation.invite_id == invite["id"],
                    DateInviteLocation.is_finalized.is_(True),
                )
                .values(location_snapshot=None)
            )
            await session.flush()
        result = _data(
            await async_client.patch(
                f"{_BASE}/{invite['id']}/finalized-location",
                headers=headers,
                json={"image_url": image, "image_file_id": None},
            )
        )
        assert result == {**original, "image_url": image, "image_file_id": None}
        detail = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
        assert detail["locations"][0]["location"] == result
        view = _data(await async_client.get(f"{_BASE}/guest/view", headers=_guest_headers(guest["token"])))
        assert view["finalized_location"]["image_url"] == image
        assert view["finalized_location"]["name"] == original["name"]
        library = _data(await async_client.get(f"{_BASE}/locations/", headers=headers))
        assert next(item for item in library["items"] if item["id"] == location_id) == original


@pytest.mark.parametrize("unavailable", ["other_host", "open", "deleted", "missing"])
async def test_patch_finalized_location_given_unavailable_invite_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    unavailable: str,
) -> None:
    owner = auth_headers(
        await async_login(
            async_client,
            await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE})),
        )
    )
    invite = await _create_invite(async_client, owner)
    if unavailable != "open":
        await _finalize_for_image_test(async_client, owner, invite)
    headers = owner
    if unavailable == "other_host":
        headers = auth_headers(
            await async_login(
                async_client,
                await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE})),
            )
        )
    if unavailable == "deleted":
        _data(await async_client.delete(f"{_BASE}/{invite['id']}", headers=owner))
    invite_id = invite["id"] if unavailable != "missing" else invite["id"] + 999

    response = await async_client.patch(
        f"{_BASE}/{invite_id}/finalized-location",
        headers=headers,
        json={"image_url": "https://example.com/new.jpg"},
    )

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "RES_NOT_FOUND"


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "不可改名"},
        {"address": "不可改地址"},
        {"image_url": "javascript:alert(1)"},
        {"image_url": "https://"},
        {"image_url": "https://example.com/" + "x" * 2048},
    ],
)
async def test_patch_finalized_location_given_immutable_field_or_invalid_url_will_reject_validation(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    payload: dict[str, str],
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    await _finalize_for_image_test(async_client, headers, invite)

    response = await async_client.patch(f"{_BASE}/{invite['id']}/finalized-location", headers=headers, json=payload)

    assert response.status_code == 422, response.text
    detail = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
    assert detail["locations"][0]["location"]["image_url"] is None


async def test_patch_finalized_location_given_missing_image_file_will_return_not_found_without_changing_snapshot(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DATE_INVITE}))
    headers = auth_headers(await async_login(async_client, credentials))
    invite = await _create_invite(async_client, headers)
    finalized = await _finalize_for_image_test(async_client, headers, invite)

    response = await async_client.patch(
        f"{_BASE}/{invite['id']}/finalized-location",
        headers=headers,
        json={"image_file_id": 999999999},
    )

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "RES_NOT_FOUND"
    detail = _data(await async_client.get(f"{_BASE}/{invite['id']}", headers=headers))
    assert detail["locations"][0]["location"] == finalized["locations"][0]["location"]


async def test_host_routes_given_user_without_module_will_return_403_while_guest_routes_stay_open(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """DATE_INVITE router guard 套用到 owner 端路由；guest 端不掛 require_module，無模組者也不受影響。"""
    credentials = await api_user_factory.create(module_codes=frozenset())
    headers = auth_headers(await async_login(async_client, credentials))

    host_responses = [
        await async_client.get(f"{_BASE}/", headers=headers),
        await async_client.post(f"{_BASE}/", headers=headers, json={}),
        await async_client.get(f"{_BASE}/1", headers=headers),
        await async_client.get(f"{_BASE}/locations/", headers=headers),
        await async_client.post(f"{_BASE}/locations/", headers=headers, json={"name": "不可建立"}),
        await async_client.post(f"{_BASE}/1/guests", headers=headers, json={}),
        await async_client.post(f"{_BASE}/1/finalize", headers=headers, json={}),
    ]
    guest_response = await async_client.get(f"{_BASE}/guest/view", headers={**headers, **_guest_headers("invalid")})

    assert [response.status_code for response in host_responses] == [403] * len(host_responses)
    # 訪客端以 token 存取：無效 token 回 404（邀請連結無效），而非模組 403
    assert guest_response.status_code == 404
