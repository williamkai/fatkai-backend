"""為 finance 與 nutrition 數值欄位補上 DB CHECK 約束。

升級前先唯讀檢查違規資料列；有違規時列出資料表與 id 後中止，不自動修改資料。
CHECK 屬交易式 DDL，失敗時整個 revision 回滾，人工修正資料後可重跑。
復原方式見 docs/operations/migration-failure-recovery.md。

Revision ID: c9a5e1b7f3d6
Revises: b8f4d0a6e2c5
Create Date: 2026-10-30 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9a5e1b7f3d6"
down_revision: str | Sequence[str] | None = "b8f4d0a6e2c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 錯誤訊息最多列出的違規 id 數量
_MAX_LISTED_IDS = 20

_NON_NEGATIVE_REQUIRED_FOOD = ("calories", "protein", "fat", "carbohydrates")
_NON_NEGATIVE_NULLABLE_FOOD = ("saturated_fat", "trans_fat", "sugar", "fiber", "sodium", "caffeine")
_NON_NEGATIVE_DIET_LOG = ("logged_calories", "logged_protein", "logged_fat", "logged_carbs", "logged_sodium")

# (資料表, 約束名稱, CHECK 條件)；約束名稱須與 ORM 模型一致
_CONSTRAINTS: tuple[tuple[str, str, str], ...] = (
    ("finance_goals", "ck_finance_goal_target_amount_positive", "target_amount > 0"),
    (
        "finance_budgets",
        "ck_finance_budget_total_limit_positive",
        "total_limit_amount IS NULL OR total_limit_amount > 0",
    ),
    ("finance_budget_items", "ck_finance_budget_item_limit_positive", "limit_amount > 0"),
    (
        "finance_transactions",
        "ck_finance_transaction_transfer_distinct_account",
        "transfer_account_id IS NULL OR transfer_account_id <> account_id",
    ),
    ("finance_accounts", "ck_finance_account_parent_not_self", "parent_id IS NULL OR parent_id <> id"),
    *(("food_items", f"ck_food_item_{c}_non_negative", f"{c} >= 0") for c in _NON_NEGATIVE_REQUIRED_FOOD),
    *(
        ("food_items", f"ck_food_item_{c}_non_negative", f"{c} IS NULL OR {c} >= 0")
        for c in _NON_NEGATIVE_NULLABLE_FOOD
    ),
    *(("diet_logs", f"ck_diet_log_{c}_non_negative", f"{c} >= 0") for c in _NON_NEGATIVE_DIET_LOG),
    (
        "diet_logs",
        "ck_diet_log_meal_type",
        "meal_type IN ('breakfast', 'lunch', 'dinner', 'snack')",
    ),
)


def _find_violations() -> list[str]:
    """唯讀查出違反任一新約束的資料列；NULL 判定結果視為通過，與 CHECK 語意一致。"""
    bind = op.get_bind()
    problems: list[str] = []
    for table, name, condition in _CONSTRAINTS:
        # table / name / condition 皆為本檔常數，不含外部輸入
        query = sa.text(
            f"SELECT id FROM {table} WHERE NOT COALESCE(({condition}), TRUE) ORDER BY id LIMIT :limit"  # noqa: S608
        )
        ids = bind.execute(query, {"limit": _MAX_LISTED_IDS + 1}).scalars().all()
        if ids:
            shown = ", ".join(str(i) for i in ids[:_MAX_LISTED_IDS])
            suffix = "…（僅列出前幾筆）" if len(ids) > _MAX_LISTED_IDS else ""
            problems.append(f"{table}（{name}）id: {shown}{suffix}")
    return problems


def upgrade() -> None:
    """先檢查歷史資料，再建立 CHECK 約束。"""
    problems = _find_violations()
    if problems:
        raise RuntimeError(
            "下列資料列違反即將新增的 CHECK 約束；migration 不會自動修改資料，"
            "請先人工修正後再執行；復原方式見 docs/operations/migration-failure-recovery.md：" + "；".join(problems)
        )
    for table, name, condition in _CONSTRAINTS:
        op.create_check_constraint(name, table, condition)


def downgrade() -> None:
    """移除 CHECK 約束；不涉及資料變更，可無損還原。"""
    for table, name, _ in reversed(_CONSTRAINTS):
        op.drop_constraint(name, table, type_="check")
