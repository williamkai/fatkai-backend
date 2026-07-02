from sqlalchemy.orm import noload

from app.features.fitness.models import Exercise


def exercise_scalar_opts() -> tuple:
    """Exercise 完全不載入任何 relationship（僅 scalar 欄位）。"""
    return (
        noload(Exercise.parent),
        noload(Exercise.creator),
        noload(Exercise.last_editor),
        noload(Exercise.children),
        noload(Exercise.image_file),
    )
