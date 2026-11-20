"""Payment 的 PostgreSQL 約束：以真實 migration schema 驗證永久金流紀錄的不變條件。"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.shop.models import Order, Payment
from app.shared.constants import PaymentStatus
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, build_shop_order, build_shop_payment

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _add_order(session: AsyncSession, *, user_id: int) -> Order:
    order = build_shop_order(user_id=user_id)
    session.add(order)
    await session.flush()
    return order


async def test_payment_given_second_pending_for_same_order_will_violate_partial_unique_index(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        order = await _add_order(session, user_id=user_id)
        session.add(build_shop_payment(order_id=order.id))
        await session.flush()

        with pytest.raises(IntegrityError, match="uq_shop_payment_order_pending"):
            async with session.begin_nested():
                session.add(build_shop_payment(order_id=order.id))
                await session.flush()


async def test_payment_given_pending_and_superseded_for_same_order_will_accept_both(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        order = await _add_order(session, user_id=user_id)
        session.add_all(
            [
                build_shop_payment(order_id=order.id),
                build_shop_payment(order_id=order.id, status=PaymentStatus.SUPERSEDED),
            ]
        )
        await session.flush()

        statuses = (await session.scalars(select(Payment.status).where(Payment.order_id == order.id))).all()

    assert sorted(statuses) == sorted([PaymentStatus.PENDING.value, PaymentStatus.SUPERSEDED.value])


async def test_payment_given_duplicate_merchant_trade_no_across_orders_will_violate_unique_constraint(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        first_order = await _add_order(session, user_id=user_id)
        second_order = await _add_order(session, user_id=user_id)
        payment = build_shop_payment(order_id=first_order.id)
        session.add(payment)
        await session.flush()

        with pytest.raises(IntegrityError, match="uq_shop_payment_merchant_trade_no"):
            async with session.begin_nested():
                session.add(build_shop_payment(order_id=second_order.id, merchant_trade_no=payment.merchant_trade_no))
                await session.flush()


@pytest.mark.parametrize("status", [PaymentStatus.PENDING, PaymentStatus.FAILED, PaymentStatus.SUPERSEDED])
async def test_payment_given_needs_refund_without_succeeded_status_will_violate_check_constraint(
    status: PaymentStatus,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        order = await _add_order(session, user_id=user_id)

        with pytest.raises(IntegrityError, match="ck_shop_payment_needs_refund_succeeded"):
            async with session.begin_nested():
                session.add(build_shop_payment(order_id=order.id, status=status, needs_refund=True))
                await session.flush()


async def test_payment_given_needs_refund_with_succeeded_status_will_accept_unapplied_payment(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        order = await _add_order(session, user_id=user_id)
        session.add(build_shop_payment(order_id=order.id, status=PaymentStatus.SUCCEEDED, needs_refund=True))
        await session.flush()

        row = (
            await session.execute(select(Payment.status, Payment.needs_refund).where(Payment.order_id == order.id))
        ).one()

    assert row == (PaymentStatus.SUCCEEDED.value, True)


async def test_payment_given_zero_amount_will_violate_check_constraint(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        order = await _add_order(session, user_id=user_id)

        with pytest.raises(IntegrityError, match="ck_shop_payment_amount_min"):
            async with session.begin_nested():
                session.add(build_shop_payment(order_id=order.id, amount=0))
                await session.flush()


async def test_payment_given_unknown_status_will_violate_check_constraint(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        order = await _add_order(session, user_id=user_id)

        with pytest.raises(IntegrityError, match="ck_shop_payment_status"):
            async with session.begin_nested():
                session.add(build_shop_payment(order_id=order.id, status="unknown"))
                await session.flush()
