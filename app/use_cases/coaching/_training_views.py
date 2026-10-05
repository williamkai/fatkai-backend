from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from app.core.exceptions import BusinessError
from app.features.coaching.models import (
    TrainingOverride,
    TrainingOverrideSet,
    TrainingProgram,
    TrainingProgramDay,
    TrainingProgramDaySet,
    TrainingTemplate,
    TrainingTemplateSet,
)
from app.features.fitness.models import Exercise
from app.features.fitness.repositories import ExerciseRepository
from app.use_cases.coaching.schemas import (
    OverrideRead,
    ProgramDayRead,
    ProgramRead,
    TemplateRead,
    TrainingContentRead,
    TrainingSetRead,
    TrainingSource,
)

type SetRow = TrainingTemplateSet | TrainingProgramDaySet | TrainingOverrideSet
"""模板、計畫某天、特別安排三種組數子表列。"""


@dataclass(frozen=True, slots=True)
class ExerciseInfo:
    name: str | None
    part: str | None
    image_url: str | None
    available: bool


@dataclass(frozen=True, slots=True)
class ResolvedDay:
    """某關係在某天解析出的訓練來源與內容（ORM 列，尚未轉成 DTO）。"""

    source: TrainingSource
    override_id: int | None
    program_id: int | None
    title: str | None
    note: str | None
    rows: Sequence[SetRow]


async def ensure_public_exercises(exercise_repo: ExerciseRepository, exercise_ids: Iterable[int]) -> None:
    """課表只能引用存活的 Public Exercise（教練的 Private Exercise 或他人的 Fork 一律拒絕）；一次批次查詢。"""
    wanted = set(exercise_ids)
    found = await exercise_repo.list_public_active_ids(sorted(wanted))
    missing = wanted - found
    if missing:
        raise BusinessError(message=f"動作不存在、已被刪除或不是公開動作：{sorted(missing)}")


async def load_exercise_info(exercise_repo: ExerciseRepository, exercise_ids: Iterable[int]) -> dict[int, ExerciseInfo]:
    """批次載入動作顯示資料；已軟刪除的動作 available=False。"""
    exercises: list[Exercise] = await exercise_repo.list_for_display(sorted(set(exercise_ids)))
    return {
        item.id: ExerciseInfo(
            name=item.name,
            part=item.part,
            image_url=item.image_url,
            available=item.deleted_at is None,
        )
        for item in exercises
    }


def row_exercise_ids(rows: Iterable[SetRow]) -> set[int]:
    return {row.exercise_id for row in rows}


def to_set_read(row: SetRow, infos: Mapping[int, ExerciseInfo]) -> TrainingSetRead:
    info = infos.get(row.exercise_id)
    return TrainingSetRead(
        set_order=row.set_order,
        exercise_id=row.exercise_id,
        exercise_name=info.name if info else None,
        exercise_part=info.part if info else None,
        exercise_image_url=info.image_url if info else None,
        exercise_available=info.available if info else False,
        reps=row.reps,
        weight=row.weight,
        rpe=row.rpe,
        rest_seconds=row.rest_seconds,
        note=row.note,
    )


def to_content_read(
    title: str | None,
    note: str | None,
    rows: Sequence[SetRow],
    infos: Mapping[int, ExerciseInfo],
) -> TrainingContentRead:
    return TrainingContentRead(title=title, note=note, sets=[to_set_read(row, infos) for row in rows])


def to_template_read(template: TrainingTemplate, infos: Mapping[int, ExerciseInfo]) -> TemplateRead:
    return TemplateRead(
        id=template.id,
        version=template.version,
        title=template.title,
        note=template.note,
        sets=[to_set_read(row, infos) for row in template.sets],
        created_at=template.created_at,
        updated_at=template.updated_at,
    )


def to_program_read(program: TrainingProgram, infos: Mapping[int, ExerciseInfo]) -> ProgramRead:
    return ProgramRead(
        id=program.id,
        relationship_id=program.relationship_id,
        version=program.version,
        days=[
            ProgramDayRead(
                weekday=day.weekday,
                title=day.title,
                note=day.note,
                sets=[to_set_read(row, infos) for row in day.sets],
            )
            for day in program.days
        ],
        created_at=program.created_at,
        updated_at=program.updated_at,
    )


def to_override_read(override: TrainingOverride, infos: Mapping[int, ExerciseInfo]) -> OverrideRead:
    return OverrideRead(
        id=override.id,
        relationship_id=override.relationship_id,
        override_date=override.override_date,
        title=override.title,
        note=override.note,
        sets=[to_set_read(row, infos) for row in override.sets],
        created_at=override.created_at,
        updated_at=override.updated_at,
    )


def program_ids_of(program: TrainingProgram) -> set[int]:
    return row_exercise_ids(row for day in program.days for row in day.sets)


def find_program_day(program: TrainingProgram | None, weekday: int) -> TrainingProgramDay | None:
    if program is None:
        return None
    return next((day for day in program.days if day.weekday == weekday), None)


def resolve_day(
    relationship_id: int,
    target_date: date,
    overrides: Mapping[tuple[int, date], TrainingOverride],
    programs: Mapping[int, TrainingProgram],
) -> ResolvedDay:
    """該日有特別安排就整天取代；否則取週期計畫對應的星期（沒有該星期格子＝休息）；都沒有則 none（D4c）。"""
    override = overrides.get((relationship_id, target_date))
    if override is not None:
        return ResolvedDay("override", override.id, None, override.title, override.note, override.sets)
    program = programs.get(relationship_id)
    if program is None:
        return ResolvedDay("none", None, None, None, None, [])
    day = find_program_day(program, target_date.isoweekday())
    if day is None:
        return ResolvedDay("program", None, program.id, None, None, [])
    return ResolvedDay("program", None, program.id, day.title, day.note, day.sets)
