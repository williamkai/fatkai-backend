from __future__ import annotations

from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError, NotFoundError
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.user_preferences_schema import UserPreferences
from app.features.user.schemas.user_schema import AvailableModuleRead, ModuleApplyResult, UserProfileUpdate, UserRead
from app.shared.constants import ModuleAccessStatus, ModuleCode


def _merge_preferences(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """將 PATCH partial 合併進既有 preferences；各清單（含 food_recommendation 的清單與營養素設定）為整包替換。"""
    result: dict[str, Any] = dict(current)
    for key, value in patch.items():
        if key == "diet_log" and isinstance(value, dict):
            diet_log: dict[str, Any] = dict(result.get("diet_log") or {})
            if "search_keywords" in value:
                diet_log["search_keywords"] = value["search_keywords"]
            for sub_key, sub_value in value.items():
                if sub_key != "search_keywords":
                    diet_log[sub_key] = sub_value
            result["diet_log"] = diet_log
        elif key == "note" and isinstance(value, dict):
            note: dict[str, Any] = dict(result.get("note") or {})
            if "tag_shortcuts" in value:
                note["tag_shortcuts"] = value["tag_shortcuts"]
            for sub_key, sub_value in value.items():
                if sub_key != "tag_shortcuts":
                    note[sub_key] = sub_value
            result["note"] = note
        elif key == "food_recommendation" and isinstance(value, dict):
            # 各清單與各營養素設定皆整組替換，未送的 key 保持不變
            result["food_recommendation"] = {**(result.get("food_recommendation") or {}), **value}
        else:
            result[key] = value
    return result


class UserService:
    def __init__(
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo

    async def get_me(self, user_id: int) -> UserRead:
        user = await self.user_repo.get_full_by_id(user_id)
        return UserRead.model_validate(user)

    async def update_me(self, user_id: int, obj_in: UserProfileUpdate) -> UserRead:
        update_data = obj_in.model_dump(exclude_unset=True)
        preferences_patch = update_data.pop("preferences", None)
        profile_data: dict[str, Any] = dict(update_data)

        if not profile_data and preferences_patch is None:
            return await self.get_me(user_id)

        # 先鎖定並重讀 Profile 再合併 preferences，避免併發 PATCH 互相覆蓋（M-005）
        profile = await self.user_repo.lock_or_create_profile(user_id)
        if preferences_patch is not None:
            merged = _merge_preferences(profile.preferences or {}, preferences_patch)
            validated = UserPreferences.model_validate(merged)
            profile_data["preferences"] = validated.model_dump(mode="json")

        user = await self.user_repo.update_profile(profile=profile, profile_data=profile_data)
        await self.session.commit()
        return UserRead.model_validate(user)

    async def get_available_modules(self, user_id: int) -> list[AvailableModuleRead]:
        user = await self.user_repo.get_with_module_access_by_id(user_id)
        system_modules = await self.system_module_repo.get_all_active()

        access_map: dict[str, ModuleAccessStatus] = {
            access.module.code: ModuleAccessStatus(access.status)
            for access in user.module_access
            if access.module is not None
        }

        return [
            AvailableModuleRead(
                code=m.code,
                name=m.name,
                description=m.description,
                current_status=access_map.get(m.code, "none"),
            )
            for m in system_modules
        ]

    async def apply_module(self, user_id: int, module_code: ModuleCode) -> ModuleApplyResult:
        module = await self.system_module_repo.get_by_code(module_code)
        if not module or not module.is_active:
            raise NotFoundError(message="該模組不存在或未開放申請")
        existing = await self.user_module_access_repo.get_record(user_id, module.id)
        if existing:
            existing_status = ModuleAccessStatus(existing.status)
            existing_result = self._existing_module_result(existing_status)
            if existing_result is not None:
                return existing_result
            if existing_status in {ModuleAccessStatus.REJECTED, ModuleAccessStatus.REVOKED}:
                reapplied = await self.user_module_access_repo.reapply_if_status_unchanged(
                    user_id=user_id,
                    module_id=module.id,
                    expected_status=existing_status,
                )
                if not reapplied:
                    await self.user_module_access_repo.refresh(existing)
                    latest_status = ModuleAccessStatus(existing.status)
                    latest_result = self._existing_module_result(latest_status)
                    return latest_result or ModuleApplyResult(
                        status=latest_status,
                        detail="申請狀態已更新，請重新確認後再申請",
                    )
                await self.session.commit()
                return ModuleApplyResult(status=ModuleAccessStatus.PENDING, detail="已重新送出申請")

        try:
            await self.user_module_access_repo.create(
                {
                    "user_id": user_id,
                    "module_id": module.id,
                    "status": ModuleAccessStatus.PENDING,
                }
            )
        except DatabaseError as db_err:
            if not isinstance(db_err.__cause__, IntegrityError):
                raise
            return await self._resolve_apply_insert_conflict(user_id, module.id, db_err)
        await self.session.commit()
        return ModuleApplyResult(status=ModuleAccessStatus.PENDING, detail="申請已送出")

    async def _resolve_apply_insert_conflict(self, user_id: int, module_id: int, cause: Exception) -> ModuleApplyResult:
        """首次無 row 時的並行 INSERT 競態（User×Admin 或 User×User 皆可能）：
        rollback 後依 winner 現況回結果，維持冪等而非未翻譯 500。"""
        await self.session.rollback()
        winner = await self.user_module_access_repo.get_record(user_id, module_id)
        if winner is None:
            raise DatabaseError(message="模組申請寫入失敗") from cause
        winner_status = ModuleAccessStatus(winner.status)
        return self._existing_module_result(winner_status) or ModuleApplyResult(
            status=winner_status,
            detail="申請狀態已更新，請重新確認後再申請",
        )

    @staticmethod
    def _existing_module_result(status: ModuleAccessStatus) -> ModuleApplyResult | None:
        if status == ModuleAccessStatus.ACTIVE:
            return ModuleApplyResult(status=status, detail="您已擁有此權限，無需重複申請")
        if status == ModuleAccessStatus.PENDING:
            return ModuleApplyResult(status=status, detail="申請審核中，請耐心等候")
        return None
