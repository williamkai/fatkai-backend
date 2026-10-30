# tests/services/test_coaching_training_services.py
"""課表 Service 單元測試：版本衝突、日期規則、授權、內容轉換。"""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.features.coaching.repositories import (
    CoachingRelationshipRepository,
    TrainingOverrideRepository,
    TrainingProgramRepository,
    TrainingTemplateRepository,
)
from app.features.coaching.schemas.training_schema import (
    OverrideUpdate,
    TemplateUpdate,
    TrainingContentInput,
    TrainingSetInput,
)
from app.features.coaching.services import TrainingOverrideService, TrainingProgramService, TrainingTemplateService
from app.features.coaching.services.training_rows import build_set_rows, content_from_rows
from app.utils.date_utils import today_tpe

pytestmark = pytest.mark.unit


def _ns(**kwargs: Any) -> Any:
    """單元測試不載入完整 ORM mapper，以 SimpleNamespace 代替 ORM 列。"""
    return SimpleNamespace(**kwargs)


class _NestedStub:
    """模擬 session.begin_nested() 的 async context manager（不吞例外）。"""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_: object) -> bool:
        return False


def _session() -> AsyncMock:
    session = AsyncMock(spec=AsyncSession)
    session.begin_nested = _NestedStub
    return session


def test_build_set_rows_given_sets_will_number_from_one_and_keep_targets() -> None:
    sets = [TrainingSetInput(exercise_id=5, reps=8, weight=Decimal("60")), TrainingSetInput(exercise_id=6, reps=10)]

    rows = build_set_rows(_ns, sets)

    assert [row.set_order for row in rows] == [1, 2]
    assert (rows[0].exercise_id, rows[0].reps, str(rows[0].weight), rows[1].weight) == (5, 8, "60.00", None)


def test_content_from_rows_given_stored_rows_will_roundtrip_to_input() -> None:
    rows = [_ns(exercise_id=5, reps=8, weight=None, rpe=None, rest_seconds=60, note="慢")]

    content = content_from_rows("標題", "備註", cast(Any, rows))

    assert (content.title, content.note) == ("標題", "備註")
    assert (content.sets[0].exercise_id, content.sets[0].rest_seconds, content.sets[0].note) == (5, 60, "慢")
    assert TrainingContentInput().is_empty and not content.is_empty


@pytest.mark.asyncio
async def test_template_update_given_stale_version_will_conflict_without_changing_template() -> None:
    repo = AsyncMock(spec=TrainingTemplateRepository)
    template = _ns(version=3, title="舊", note=None, sets=[])
    repo.get_owned.return_value = template
    service = TrainingTemplateService(_session(), repo)

    with pytest.raises(ConflictError):
        await service._update_uncommitted(1, 9, TemplateUpdate(expected_version=2, title="新"))

    assert template.title == "舊" and template.version == 3
    repo.save.assert_not_awaited()


@pytest.mark.asyncio
async def test_template_update_given_other_coach_template_will_not_found() -> None:
    repo = AsyncMock(spec=TrainingTemplateRepository)
    repo.get_owned.return_value = None
    service = TrainingTemplateService(_session(), repo)

    with pytest.raises(NotFoundError):
        await service._update_uncommitted(2, 9, TemplateUpdate(expected_version=1, title="新標題"))


@pytest.mark.asyncio
async def test_program_patch_given_missing_program_or_stale_version_will_fail_after_locking_relationship() -> None:
    program_repo = AsyncMock(spec=TrainingProgramRepository)
    relationship_repo = AsyncMock(spec=CoachingRelationshipRepository)
    relationship_repo.get_active_for_coach.return_value = _ns(id=7)
    service = TrainingProgramService(_session(), program_repo, relationship_repo)

    program_repo.get_active_by_relationship.return_value = None
    with pytest.raises(NotFoundError):
        await service._patch_uncommitted(1, 7, 1, {})
    program_repo.get_active_by_relationship.return_value = _ns(version=4, days=[])
    with pytest.raises(ConflictError):
        await service._patch_uncommitted(1, 7, 1, {})

    relationship_repo.get_active_for_coach.assert_awaited_with(7, 1, for_update=True)


@pytest.mark.asyncio
async def test_program_replace_given_ended_relationship_will_not_found_before_any_write() -> None:
    program_repo = AsyncMock(spec=TrainingProgramRepository)
    relationship_repo = AsyncMock(spec=CoachingRelationshipRepository)
    relationship_repo.get_active_for_coach.return_value = None
    service = TrainingProgramService(_session(), program_repo, relationship_repo)

    with pytest.raises(NotFoundError):
        await service._replace_uncommitted(1, 7, {})

    program_repo.add.assert_not_awaited()


def _override_service() -> tuple[TrainingOverrideService, AsyncMock, AsyncMock]:
    override_repo = AsyncMock(spec=TrainingOverrideRepository)
    relationship_repo = AsyncMock(spec=CoachingRelationshipRepository)
    return TrainingOverrideService(_session(), override_repo, relationship_repo), override_repo, relationship_repo


@pytest.mark.asyncio
async def test_override_create_given_past_date_will_reject_and_today_is_allowed() -> None:
    service, override_repo, relationship_repo = _override_service()
    relationship_repo.get_active_for_coach.return_value = _ns(id=7)
    override_repo.get_active_by_relationship_and_date.return_value = None
    override_repo.add.side_effect = lambda item: item

    with pytest.raises(BusinessError):
        await service._create_uncommitted(1, 7, today_tpe() - timedelta(days=1), TrainingContentInput())
    created = await service._create_uncommitted(1, 7, today_tpe(), TrainingContentInput(note="當天"))

    assert created.override_date == today_tpe() and created.note == "當天"


@pytest.mark.asyncio
async def test_override_create_given_existing_active_date_will_conflict() -> None:
    service, override_repo, relationship_repo = _override_service()
    relationship_repo.get_active_for_coach.return_value = _ns(id=7)
    override_repo.get_active_by_relationship_and_date.return_value = _ns(id=1)

    with pytest.raises(ConflictError):
        await service._create_uncommitted(1, 7, today_tpe() + timedelta(days=1), TrainingContentInput())

    override_repo.add.assert_not_awaited()


@pytest.mark.asyncio
async def test_override_update_given_past_override_or_taken_date_will_reject() -> None:
    service, override_repo, _ = _override_service()
    tomorrow = today_tpe() + timedelta(days=1)

    override_repo.get_active_for_coach.return_value = _ns(override_date=today_tpe() - timedelta(days=1))
    with pytest.raises(BusinessError):
        await service._update_uncommitted(1, 5, OverrideUpdate(content=TrainingContentInput()))

    override_repo.get_active_for_coach.return_value = _ns(
        override_date=today_tpe(), relationship_id=7, title=None, note=None, sets=[]
    )
    override_repo.get_active_by_relationship_and_date.return_value = _ns(id=99)
    with pytest.raises(ConflictError):
        await service._update_uncommitted(1, 5, OverrideUpdate(override_date=tomorrow))


def test_override_update_schema_given_empty_or_null_will_raise_validation_error() -> None:
    with pytest.raises(ValueError):
        OverrideUpdate()
    with pytest.raises(ValueError):
        OverrideUpdate.model_validate({"content": None})
