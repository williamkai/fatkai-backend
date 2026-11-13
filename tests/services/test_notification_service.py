# tests/services/test_notification_service.py
"""NotificationService 單元測試（Repository 與 WebPushClient 以 mock 取代）。

聚焦訂閱覆寫語意、owner-scoped 取消訂閱、VAPID 未設定短路、失效訂閱的清理，以及單一裝置失敗不得中斷其餘裝置。
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import DatabaseError, NotificationNotConfiguredError
from app.features.notification.repositories import PushSubscriptionRepository
from app.features.notification.schemas.push_subscription_schema import (
    PushNotificationPayload,
    PushSubscriptionCreate,
)
from app.features.notification.services.notification_service import NotificationService
from app.integrations.webpush.client import WebPushClient, WebPushOutcome, WebPushResult
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc
from tests.support.sqlalchemy_stubs import stub_begin_nested

_ENDPOINT = "https://fcm.googleapis.com/fcm/send/a"
_EXPIRED_ENDPOINT = "https://fcm.googleapis.com/fcm/send/expired"
_ALIVE_ENDPOINT = "https://fcm.googleapis.com/fcm/send/alive"
_DELIVERED = WebPushResult(WebPushOutcome.DELIVERED)
_EXPIRED = WebPushResult(WebPushOutcome.EXPIRED, 410)
_PAYLOAD = PushNotificationPayload(title="t", body="b", url=None)


def _token(user_id: int = 1) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name="user", active_modules=[])


def _subscription(*, id: int = 1, user_id: int = 1, endpoint: str = _ENDPOINT) -> SimpleNamespace:
    return SimpleNamespace(
        id=id, user_id=user_id, endpoint=endpoint, p256dh="p", auth="a", user_agent=None, created_at=now_utc()
    )


def _webpush(results: dict[str, WebPushResult] | None = None, *, configured: bool = True) -> AsyncMock:
    """未指定結果的 endpoint 一律視為送達。"""
    client = AsyncMock(spec=WebPushClient)
    client.is_configured = configured

    async def send(*, endpoint: str, **_kwargs: object) -> WebPushResult:
        return (results or {}).get(endpoint, _DELIVERED)

    client.send.side_effect = send
    return client


def _sent_endpoints(webpush: AsyncMock) -> list[str]:
    return [call.kwargs["endpoint"] for call in webpush.send.await_args_list]


def _svc(mock_db: AsyncMock, repo: AsyncMock | None = None, webpush: AsyncMock | None = None) -> NotificationService:
    return NotificationService(
        session=mock_db,
        subscription_repo=repo or AsyncMock(spec=PushSubscriptionRepository),
        webpush=webpush or _webpush(),
    )


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


# ── subscribe ────────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_subscribe_given_new_endpoint_will_create(mock_db: AsyncMock) -> None:
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.get_by_endpoint = AsyncMock(return_value=None)
    created = _subscription(id=10)
    repo.create = AsyncMock(return_value=created)
    svc = _svc(mock_db, repo)

    result = await svc.subscribe(
        _token(1), PushSubscriptionCreate(endpoint=_ENDPOINT, p256dh="p", auth="a", user_agent=None)
    )

    repo.create.assert_awaited_once()
    mock_db.commit.assert_awaited_once()
    assert result.id == 10


@pytest.mark.unit
@pytest.mark.asyncio
async def test_subscribe_given_existing_endpoint_owned_by_other_user_will_overwrite_ownership(
    mock_db: AsyncMock,
) -> None:
    """同一裝置換帳號登入時，既有 row 的歸屬（user_id）應直接被覆寫，而非拒絕或建新 row。"""
    repo = AsyncMock(spec=PushSubscriptionRepository)
    existing = _subscription(id=5, user_id=999, endpoint=_ENDPOINT)
    repo.get_by_endpoint = AsyncMock(return_value=existing)
    repo.update_instance = AsyncMock(return_value=_subscription(id=5, user_id=1))
    svc = _svc(mock_db, repo)

    await svc.subscribe(_token(1), PushSubscriptionCreate(endpoint=_ENDPOINT, p256dh="p", auth="a", user_agent=None))

    repo.update_instance.assert_awaited_once()
    values = repo.update_instance.await_args.args[1]
    assert values["user_id"] == 1
    repo.create.assert_not_called()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_subscribe_given_concurrent_create_race_on_new_endpoint_will_recover_instead_of_500(
    mock_db: AsyncMock,
) -> None:
    """兩個並發請求都讀到 existing=None 後其中一個先 create() 成功，
    另一個在 flush 時撞 endpoint UNIQUE 約束；不得讓 IntegrityError 裸露成不透明 500，
    應改為重新查詢贏得競態的那一筆並覆寫（比照 known-design §10／§20 的既有慣例）。"""
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.get_by_endpoint = AsyncMock(
        side_effect=[
            None,  # subscribe() 一開始的查詢：尚無既有訂閱
            _subscription(id=7, user_id=999, endpoint=_ENDPOINT),  # race 後重查：對方已建立
        ]
    )
    repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    repo.update_instance = AsyncMock(return_value=_subscription(id=7, user_id=1, endpoint=_ENDPOINT))
    stub_begin_nested(mock_db)
    svc = _svc(mock_db, repo)

    result = await svc.subscribe(
        _token(1), PushSubscriptionCreate(endpoint=_ENDPOINT, p256dh="p", auth="a", user_agent=None)
    )

    repo.create.assert_awaited_once()
    repo.update_instance.assert_awaited_once()
    values = repo.update_instance.await_args.args[1]
    assert values["user_id"] == 1
    mock_db.commit.assert_awaited_once()
    assert result.id == 7


# ── unsubscribe ──────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_unsubscribe_given_endpoint_will_delegate_to_owner_scoped_delete_and_commit(mock_db: AsyncMock) -> None:
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.delete_by_owner_and_endpoint = AsyncMock(return_value=True)
    svc = _svc(mock_db, repo)

    result = await svc.unsubscribe(_token(1), _ENDPOINT)

    repo.delete_by_owner_and_endpoint.assert_awaited_once_with(1, _ENDPOINT)
    mock_db.commit.assert_awaited_once()
    assert result is True


# ── send_to_users ────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_vapid_not_configured_will_raise(mock_db: AsyncMock) -> None:
    repo = AsyncMock(spec=PushSubscriptionRepository)
    webpush = _webpush(configured=False)

    with pytest.raises(NotificationNotConfiguredError):
        await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    repo.list_by_user_ids.assert_not_called()
    webpush.send.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_subscription_will_send_its_keys_and_payload_json(mock_db: AsyncMock) -> None:
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(return_value=[_subscription()])
    webpush = _webpush()

    await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    webpush.send.assert_awaited_once_with(endpoint=_ENDPOINT, p256dh="p", auth="a", data=_PAYLOAD.model_dump_json())
    repo.delete.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_one_device_expired_will_delete_subscription_and_still_send_to_others(
    mock_db: AsyncMock,
) -> None:
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(
        return_value=[_subscription(id=1, endpoint=_EXPIRED_ENDPOINT), _subscription(id=2, endpoint=_ALIVE_ENDPOINT)]
    )
    webpush = _webpush({_EXPIRED_ENDPOINT: _EXPIRED})

    await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    assert _sent_endpoints(webpush) == [_EXPIRED_ENDPOINT, _ALIVE_ENDPOINT]
    repo.delete.assert_awaited_once_with(1)
    mock_db.commit.assert_awaited_once()


class _ExpiringSubscription(SimpleNamespace):
    """模擬 BaseRepository.delete() 的 expire_all()：過期後讀取 id 會像 MissingGreenlet 般失敗。"""

    expired: bool = False

    @property
    def id(self) -> int:
        if self.expired:
            raise RuntimeError("MissingGreenlet")
        return self._id


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_two_expired_devices_will_delete_both_and_commit_once(mock_db: AsyncMock) -> None:
    """第一筆 delete 後全域 expire，第二筆不得再讀 ORM 屬性。"""
    first = _ExpiringSubscription(_id=1, endpoint="https://fcm.googleapis.com/fcm/send/a", p256dh="k", auth="a")
    second = _ExpiringSubscription(_id=2, endpoint="https://fcm.googleapis.com/fcm/send/b", p256dh="k", auth="a")
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(return_value=[first, second])

    async def fake_delete(_record_id: int) -> None:
        first.expired = second.expired = True

    repo.delete = AsyncMock(side_effect=fake_delete)
    webpush = _webpush({first.endpoint: _EXPIRED, second.endpoint: _EXPIRED})

    await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    assert [call.args[0] for call in repo.delete.await_args_list] == [1, 2]
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [WebPushResult(WebPushOutcome.REJECTED, 500), WebPushResult(WebPushOutcome.FAILED)],
    ids=["rejected", "failed"],
)
async def test_send_to_users_given_one_device_not_delivered_will_keep_subscription_and_still_send_to_others(
    mock_db: AsyncMock, result: WebPushResult
) -> None:
    """推播服務拒絕、逾時或無法連線都只跳過該裝置：不刪訂閱、不 commit，其餘裝置照送。"""
    broken = _subscription(id=1, endpoint="https://fcm.googleapis.com/fcm/send/broken")
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(return_value=[broken, _subscription(id=2, endpoint=_ALIVE_ENDPOINT)])
    webpush = _webpush({broken.endpoint: result})

    await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    assert _sent_endpoints(webpush) == [broken.endpoint, _ALIVE_ENDPOINT]
    repo.delete.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/a",
        "https://127.0.0.1/push",
        "https://10.0.0.5:8000/push",
        "https://db:5432/",
        "https://fcm.googleapis.com.evil.example/a",
        "https://user:pass@fcm.googleapis.com/fcm/send/a",
        "https://fcm.googleapis.com:8443/fcm/send/a",
    ],
)
def test_push_subscription_create_given_non_push_service_endpoint_will_reject(endpoint: str) -> None:
    """endpoint 非 https 或不屬於 Web Push 服務網域時拒絕，避免伺服器對內網發 POST。"""
    with pytest.raises(ValueError, match="Web Push 服務"):
        PushSubscriptionCreate(endpoint=endpoint, p256dh="p", auth="a", user_agent=None)


@pytest.mark.unit
@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/abc",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
    ],
)
def test_push_subscription_create_given_browser_push_service_endpoint_will_accept(endpoint: str) -> None:
    """主流瀏覽器的 Web Push endpoint 必須照常接受。"""
    assert PushSubscriptionCreate(endpoint=endpoint, p256dh="p", auth="a", user_agent=None).endpoint == endpoint


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_stored_non_allowlisted_endpoint_will_skip_request(mock_db: AsyncMock) -> None:
    """白名單上線前已存入的內網 endpoint，派發時必須跳過，不得發出請求。"""
    internal = _subscription(id=1, endpoint="http://127.0.0.1:6379/")
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(return_value=[internal, _subscription(id=2, endpoint=_ALIVE_ENDPOINT)])
    webpush = _webpush()

    await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    assert _sent_endpoints(webpush) == [_ALIVE_ENDPOINT]


@pytest.mark.parametrize("failing_step", ["delete", "commit"])
@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_cleanup_write_fails_will_propagate_after_all_devices_were_attempted(
    mock_db: AsyncMock, failing_step: str
) -> None:
    """失效訂閱的清理（delete／commit）失敗會往外拋讓呼叫端處理，且所有裝置都已先送過。"""
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(
        return_value=[_subscription(id=1, endpoint=_EXPIRED_ENDPOINT), _subscription(id=2, endpoint=_ALIVE_ENDPOINT)]
    )
    webpush = _webpush({_EXPIRED_ENDPOINT: _EXPIRED})
    if failing_step == "delete":
        repo.delete = AsyncMock(side_effect=DatabaseError())
    else:
        mock_db.commit = AsyncMock(side_effect=DatabaseError())

    with pytest.raises(DatabaseError):
        await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    assert _sent_endpoints(webpush) == [_EXPIRED_ENDPOINT, _ALIVE_ENDPOINT]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_subscriptions_will_release_transaction_before_network_calls(
    mock_db: AsyncMock,
) -> None:
    """推播最長等 10 秒：必須先結束唯讀 transaction，網路等待期間不占用 DB connection。"""
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(return_value=[_subscription(id=1)])
    order: list[str] = []
    mock_db.rollback.side_effect = lambda: order.append("rollback")
    webpush = AsyncMock(spec=WebPushClient)

    async def send(**_kwargs: object) -> WebPushResult:
        order.append("webpush")
        return _DELIVERED

    webpush.send.side_effect = send

    await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    assert order == ["rollback", "webpush"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_to_users_given_many_subscriptions_will_cap_concurrent_pushes(
    mock_db: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    cap = 3
    monkeypatch.setattr("app.features.notification.services.notification_service.PUSH_SEND_MAX_CONCURRENCY", cap)
    repo = AsyncMock(spec=PushSubscriptionRepository)
    repo.list_by_user_ids = AsyncMock(
        return_value=[_subscription(id=i, endpoint=f"https://fcm.googleapis.com/fcm/send/{i}") for i in range(1, 31)]
    )
    in_flight = 0
    peak = 0
    webpush = AsyncMock(spec=WebPushClient)

    async def send(**_kwargs: object) -> WebPushResult:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return _DELIVERED

    webpush.send.side_effect = send

    await _svc(mock_db, repo, webpush).send_to_users([1], _PAYLOAD)

    assert peak == cap
