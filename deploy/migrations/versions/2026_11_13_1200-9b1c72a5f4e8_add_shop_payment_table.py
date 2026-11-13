"""add_shop_payment_table

Revision ID: 9b1c72a5f4e8
Revises: 335f87499b30
Create Date: 2026-11-13 12:00:00.000000

"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# Alembic 使用的版本識別。
revision: str = "9b1c72a5f4e8"
down_revision: str | Sequence[str] | None = "335f87499b30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """建立永久 Payment 紀錄與付款嘗試約束。"""
    op.create_table(
        "shop_payments",
        *_payment_columns(),
        *_timestamp_columns(),
        sa.CheckConstraint("amount >= 1", name="ck_shop_payment_amount_min"),
        sa.CheckConstraint("status IN ('pending', 'succeeded', 'failed', 'superseded')", name="ck_shop_payment_status"),
        sa.CheckConstraint("NOT needs_refund OR status = 'succeeded'", name="ck_shop_payment_needs_refund_succeeded"),
        sa.ForeignKeyConstraint(["order_id"], ["shop_orders.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("merchant_trade_no", name="uq_shop_payment_merchant_trade_no"),
        comment="Payment 永久金流紀錄：保留每次付款嘗試與綠界通知，Unapplied Payment 標記需退款",
    )
    op.create_index(op.f("ix_shop_payments_created_at"), "shop_payments", ["created_at"], unique=False)
    op.create_index(op.f("ix_shop_payments_order_id"), "shop_payments", ["order_id"], unique=False)
    op.create_index(op.f("ix_shop_payments_status"), "shop_payments", ["status"], unique=False)
    op.create_index(
        "uq_shop_payment_order_pending",
        "shop_payments",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    """移除 Payment 紀錄與其索引。"""
    op.drop_index(
        "uq_shop_payment_order_pending", table_name="shop_payments", postgresql_where=sa.text("status = 'pending'")
    )
    op.drop_index(op.f("ix_shop_payments_status"), table_name="shop_payments")
    op.drop_index(op.f("ix_shop_payments_order_id"), table_name="shop_payments")
    op.drop_index(op.f("ix_shop_payments_created_at"), table_name="shop_payments")
    op.drop_table("shop_payments")


def _payment_columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("order_id", sa.Integer(), nullable=False, comment="訂單ID"),
        sa.Column("merchant_trade_no", sa.String(length=20), nullable=False, comment="Shop 發給金流業者的我方交易編號"),
        sa.Column("amount", sa.Integer(), nullable=False, comment="付款金額 (新台幣整數元，至少 1 元)"),
        sa.Column(
            "status", sa.String(length=20), server_default="pending", nullable=False, comment="付款嘗試狀態 (ADR-0016)"
        ),
        sa.Column(
            "needs_refund",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="是否需退款 (Unapplied Payment)",
        ),
        sa.Column("provider_trade_no", sa.String(length=20), nullable=True, comment="金流業者的交易編號"),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True, comment="金流業者回報的付款時間 (UTC)"),
        sa.Column("provider_payload", postgresql.JSONB(), nullable=True, comment="金流業者通知的原始欄位"),
    ]


def _timestamp_columns() -> list[sa.Column[datetime]]:
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="建立時間 (UTC)",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="最後更新時間 (UTC)",
        ),
    ]
