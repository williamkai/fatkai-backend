"""Finance TransactionCreate schema 單元測試（H-07）。"""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.features.finance.schemas.transaction_schema import TransactionCreate, TransactionListParams, TransactionUpdate


def _base_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "account_id": 1,
        "transaction_type": "expense",
        "category_id": 10,
        "amount": "100.00",
        "transaction_at": datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC),
    }
    data.update(overrides)
    return data


@pytest.mark.unit
def test_transaction_create_given_expense_with_transfer_account_id_will_strip_field() -> None:
    """非 transfer：多餘 transfer_account_id 清為 null。"""
    parsed = TransactionCreate.model_validate(_base_payload(transfer_account_id=99))
    assert parsed.transfer_account_id is None


@pytest.mark.unit
def test_transaction_create_given_note_over_1000_chars_will_raise() -> None:
    """M-SP2-B03-04：note比照merchant／description補上長度上限，避免list response無上限放大。"""
    with pytest.raises(ValidationError, match="note"):
        TransactionCreate.model_validate(_base_payload(note="A" * 1001))


@pytest.mark.unit
def test_transaction_create_given_note_at_1000_chars_will_pass() -> None:
    parsed = TransactionCreate.model_validate(_base_payload(note="A" * 1000))
    assert parsed.note is not None
    assert len(parsed.note) == 1000


@pytest.mark.unit
def test_transaction_update_given_note_over_1000_chars_will_raise() -> None:
    """M-SP2-B03-04：PATCH路徑同樣需要note長度上限。"""
    with pytest.raises(ValidationError, match="note"):
        TransactionUpdate.model_validate({"note": "A" * 1001})


@pytest.mark.unit
def test_transaction_list_params_given_reversed_date_range_will_raise() -> None:
    """M-SP2-B03-05：反向日期範圍必須在schema層拒絕，而非讓DB回200空集合。"""
    with pytest.raises(ValidationError, match="end_date 不可早於 start_date"):
        TransactionListParams.model_validate({"start_date": "2026-08-01", "end_date": "2026-07-01"})


@pytest.mark.unit
def test_transaction_list_params_given_forward_date_range_will_pass() -> None:
    parsed = TransactionListParams.model_validate({"start_date": "2026-07-01", "end_date": "2026-08-01"})
    assert parsed.start_date is not None
    assert parsed.end_date is not None


@pytest.mark.unit
def test_transaction_create_given_transfer_without_target_will_raise() -> None:
    """transfer：缺 transfer_account_id 回 422。"""
    with pytest.raises(ValidationError):
        TransactionCreate.model_validate(
            _base_payload(
                transaction_type="transfer",
                category_id=None,
                transfer_account_id=None,
            )
        )


@pytest.mark.unit
def test_transaction_create_given_transfer_same_account_will_raise() -> None:
    """transfer：來源與目標相同回 422。"""
    with pytest.raises(ValidationError):
        TransactionCreate.model_validate(
            _base_payload(
                transaction_type="transfer",
                account_id=5,
                category_id=None,
                transfer_account_id=5,
            )
        )


@pytest.mark.unit
def test_transaction_create_given_expense_without_category_will_raise() -> None:
    """expense：缺 category_id 回 422。"""
    with pytest.raises(ValidationError):
        TransactionCreate.model_validate(_base_payload(category_id=None))


@pytest.mark.unit
def test_transaction_create_given_transfer_will_clear_category_id() -> None:
    """transfer：不需分類，多餘 category_id 清為 null。"""
    parsed = TransactionCreate.model_validate(
        _base_payload(
            transaction_type="transfer",
            category_id=10,
            transfer_account_id=2,
        )
    )
    assert parsed.category_id is None
    assert parsed.transfer_account_id == 2


@pytest.mark.unit
def test_transaction_update_given_explicit_null_category_will_raise() -> None:
    """M-R3-03：PATCH explicit null category_id 回 422。"""
    with pytest.raises(ValidationError):
        TransactionUpdate.model_validate({"category_id": None})


@pytest.mark.unit
def test_transaction_update_given_omit_category_will_pass() -> None:
    """省略 category_id 不應觸發驗證錯誤。"""
    parsed = TransactionUpdate.model_validate({"amount": "200.00"})
    assert "category_id" not in parsed.model_fields_set
