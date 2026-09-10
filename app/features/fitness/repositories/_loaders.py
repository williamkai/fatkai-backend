from sqlalchemy.orm import joinedload, noload

from app.features.fitness.models import Exercise


def exercise_scalar_opts() -> tuple:
    """Exercise 完全不載入 relationship（僅 scalar 欄位）。"""
    return (
        noload(Exercise.parent),
        noload(Exercise.creator),
        noload(Exercise.last_editor),
        noload(Exercise.children),
        noload(Exercise.image_file),
    )


def exercise_read_opts() -> tuple:
    """Exercise 讀取用：預載代表圖片（image_file），其餘 relationship 不載入。"""
    return (
        noload(Exercise.parent),
        noload(Exercise.creator),
        noload(Exercise.last_editor),
        noload(Exercise.children),
        joinedload(Exercise.image_file),
    )
