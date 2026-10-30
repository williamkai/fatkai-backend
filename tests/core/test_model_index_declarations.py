# tests/core/test_model_index_declarations.py
"""模型索引宣告：FK 必須有索引、冗餘索引不得存在、PWA /sync 複合索引必須存在。"""

import pytest

from app.features.coaching.models.coaching_relationship import CoachingRelationship
from app.features.date_invite.models.date_invite_response import DateInviteResponse
from app.features.date_invite.models.date_location import DateLocation
from app.features.finance.models.finance_transaction import FinanceTransaction
from app.features.note.models.note import Note


def _index_columns(model: type) -> dict[str, list[str]]:
    table = model.__table__  # type: ignore[attr-defined]
    return {idx.name: [c.name for c in idx.columns] for idx in table.indexes}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("model", "column"),
    [
        (CoachingRelationship, "ended_by_user_id"),
        (DateInviteResponse, "selected_location_id"),
        (DateLocation, "image_file_id"),
    ],
)
def test_foreign_key_given_model_will_have_single_column_index(model: type, column: str) -> None:
    assert [column] in _index_columns(model).values()


@pytest.mark.unit
def test_note_given_composite_visibility_index_will_not_keep_redundant_single_index() -> None:
    indexes = _index_columns(Note)
    assert "ix_notes_visibility" not in indexes
    assert indexes["ix_notes_visibility_updated"] == ["visibility", "updated_at"]


@pytest.mark.unit
def test_finance_transaction_given_sync_query_will_have_user_updated_id_index() -> None:
    assert _index_columns(FinanceTransaction)["ix_finance_transaction_user_updated"] == ["user_id", "updated_at", "id"]
