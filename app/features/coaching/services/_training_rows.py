from collections.abc import Callable, Sequence

from app.features.coaching.models import TrainingOverrideSet, TrainingProgramDaySet, TrainingTemplateSet
from app.features.coaching.schemas.training_schema import TrainingContentInput, TrainingSetInput


def build_set_rows[T](factory: Callable[..., T], sets: Sequence[TrainingSetInput]) -> list[T]:
    """把目標輸入轉成子表列；set_order 依陣列順序從 1 起算。"""
    return [
        factory(
            set_order=index,
            exercise_id=item.exercise_id,
            reps=item.reps,
            weight=item.weight,
            rpe=item.rpe,
            rest_seconds=item.rest_seconds,
            note=item.note,
        )
        for index, item in enumerate(sets, start=1)
    ]


def content_from_rows(
    title: str | None,
    note: str | None,
    rows: Sequence[TrainingTemplateSet | TrainingProgramDaySet | TrainingOverrideSet],
) -> TrainingContentInput:
    """把已存的快照轉回內容輸入，供「從模板／計畫某天複製」使用。"""
    return TrainingContentInput(
        title=title,
        note=note,
        sets=[TrainingSetInput.model_validate(row, from_attributes=True) for row in rows],
    )
