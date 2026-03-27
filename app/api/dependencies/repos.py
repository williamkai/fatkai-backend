# app/api/dependencies/repos.py
from collections.abc import Callable
from typing import Annotated, Protocol

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import get_db
from app.repositories import (
    BodyMetricLogRepository,
    DietLogRepository,
    EmailVerificationTokenRepository,
    ExerciseRepository,
    FileResourceRepository,
    FoodItemRepository,
    NoteRepository,
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
    WorkoutSessionRepository,
    WorkoutSetRepository,
)
from app.repositories.base import BaseRepository

__all__ = [
    "UserRepoDep",
    "RoleRepoDep",
    "ProfileRepoDep",
    "SystemModuleRepoDep",
    "UserModuleAccessRepoDep",
    "DietLogRepoDep",
    "FoodItemRepoDep",
    "ExerciseRepoDep",
    "WorkoutSessionRepoDep",
    "WorkoutSetRepoDep",
    "FileResourceRepoDep",
    "NoteRepoDep",
    "BodyMetricRepoDep",
    "EmailVerificationTokenRepoDep",
]


class _RepoConstructor[T](Protocol):
    def __call__(self, db: AsyncSession) -> T: ...


def get_repo[T: BaseRepository](repo_class: _RepoConstructor[T]) -> Callable[[AsyncSession], T]:
    """泛型 Repo 依賴工廠"""

    def _get_repo(db: Annotated[AsyncSession, Depends(get_db)]) -> T:
        return repo_class(db)

    return _get_repo


UserRepoDep = Annotated[UserRepository, Depends(get_repo(UserRepository))]
RoleRepoDep = Annotated[UserRoleRepository, Depends(get_repo(UserRoleRepository))]
ProfileRepoDep = Annotated[UserProfileRepository, Depends(get_repo(UserProfileRepository))]
SystemModuleRepoDep = Annotated[SystemModuleRepository, Depends(get_repo(SystemModuleRepository))]
UserModuleAccessRepoDep = Annotated[UserModuleAccessRepository, Depends(get_repo(UserModuleAccessRepository))]
DietLogRepoDep = Annotated[DietLogRepository, Depends(get_repo(DietLogRepository))]
FoodItemRepoDep = Annotated[FoodItemRepository, Depends(get_repo(FoodItemRepository))]
ExerciseRepoDep = Annotated[ExerciseRepository, Depends(get_repo(ExerciseRepository))]
WorkoutSessionRepoDep = Annotated[WorkoutSessionRepository, Depends(get_repo(WorkoutSessionRepository))]
WorkoutSetRepoDep = Annotated[WorkoutSetRepository, Depends(get_repo(WorkoutSetRepository))]
FileResourceRepoDep = Annotated[FileResourceRepository, Depends(get_repo(FileResourceRepository))]
NoteRepoDep = Annotated[NoteRepository, Depends(get_repo(NoteRepository))]
BodyMetricRepoDep = Annotated[BodyMetricLogRepository, Depends(get_repo(BodyMetricLogRepository))]
EmailVerificationTokenRepoDep = Annotated[
    EmailVerificationTokenRepository, Depends(get_repo(EmailVerificationTokenRepository))
]
