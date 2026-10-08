from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.nutrition.models import FoodItem, FoodVendor, FoodVendorItem
from app.features.nutrition.repositories import FoodCategoryRepository, FoodItemRepository, FoodVendorRepository
from app.features.nutrition.schemas.food_import_schema import (
    FoodImportItemResult,
    FoodImportRequest,
    FoodImportResult,
    FoodImportStatus,
)
from app.features.nutrition.use_cases._food_import_plan import (
    ImportContext,
    PlannedItem,
    plan_fork_updates,
    plan_import,
)


class ImportFoodCatalogUseCase:
    def __init__(
        self,
        session: AsyncSession,
        food_item_repo: FoodItemRepository,
        food_vendor_repo: FoodVendorRepository,
        food_category_repo: FoodCategoryRepository,
    ) -> None:
        self.session = session
        self.food_item_repo = food_item_repo
        self.food_vendor_repo = food_vendor_repo
        self.food_category_repo = food_category_repo

    async def execute(self, admin_user_id: int, request: FoodImportRequest) -> FoodImportResult:
        """預檢全部項目後才寫入：試跑只回報；任何一筆失敗則整批不寫入並回報全部問題。"""
        vendor = await self._get_vendor(request.vendor_code)
        planned = plan_import(request, await self._load_context(request, vendor.id, admin_user_id))
        await self._plan_forks(request, planned)
        failed = [p for p in planned if p.status is FoodImportStatus.FAILED]
        if request.dry_run:
            return self._build_result(planned, dry_run=True, created_ids={})
        if failed:
            report = self._build_result(planned, dry_run=False, created_ids={})
            raise BusinessError(
                message=f"匯入內容有 {len(failed)} 筆問題，整批未寫入", data=report.model_dump(mode="json")
            )
        created_ids = await self._apply(planned)
        await self.session.commit()
        return self._build_result(planned, dry_run=False, created_ids=created_ids)

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_vendor(self, vendor_code: str) -> FoodVendor:
        if not (vendor := await self.food_vendor_repo.get_active_by_code(vendor_code)):
            raise NotFoundError(message=f"找不到啟用中的廠商：{vendor_code}")
        return vendor

    async def _plan_forks(self, request: FoodImportRequest, planned: list[PlannedItem]) -> None:
        """update_forks 時，找出要更新的公開食物的 Fork 並規劃變更（在公開食物被改寫之前）。"""
        root_ids = {p.food.id for p in planned if p.food is not None and p.changes}
        if request.update_forks and request.on_existing == "update" and root_ids:
            plan_fork_updates(planned, await self.food_item_repo.list_forks_of(root_ids))

    async def _load_context(self, request: FoodImportRequest, vendor_id: int, admin_user_id: int) -> ImportContext:
        """一次取齊規劃所需的資料庫快照，不在迴圈中查詢。"""
        categories = await self.food_category_repo.list_all(include_inactive=False)
        link_ids = {i.link_to_food_item_id for i in request.items if i.link_to_food_item_id is not None}
        targets = await self.food_item_repo.list_public_roots_by_ids(link_ids) if link_ids else []
        return ImportContext(
            vendor_id=vendor_id,
            category_ids={category.code: category.id for category in categories},
            vendor_roots=await self.food_item_repo.list_public_roots_with_vendor(vendor_id),
            name_roots=await self.food_item_repo.list_public_roots_by_lower_names(
                {item.name.lower() for item in request.items}
            ),
            link_targets={food.id: food for food in targets},
            admin_user_id=admin_user_id,
        )

    async def _apply(self, planned: list[PlannedItem]) -> dict[int, int]:
        """寫入新建、連結與更新，回傳 {項目 index: 新建 FoodItem id}。"""
        creating = [p for p in planned if p.status is FoodImportStatus.CREATED and p.new_row is not None]
        try:
            created = await self.food_item_repo.create_many([p.new_row for p in creating if p.new_row])
            created_ids = {plan.index: food.id for plan, food in zip(creating, created, strict=True)}
            await self.food_item_repo.add_vendor_items(self._listing_rows(planned, created_ids))
            await self.food_item_repo.apply_changes(self._entity_changes(planned))
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="匯入時發生唯一性衝突（可能有並行寫入），請重試") from db_err
            raise
        return created_ids

    @staticmethod
    def _listing_rows(planned: list[PlannedItem], created_ids: dict[int, int]) -> list[dict[str, Any]]:
        """新建與連結項目要新增的廠商關聯；新建者補上剛取得的 food_item_id。"""
        rows: list[dict[str, Any]] = []
        for plan in planned:
            if plan.listing_row is None or plan.status not in (FoodImportStatus.CREATED, FoodImportStatus.LINKED):
                continue
            food_id = created_ids.get(plan.index) or plan.listing_row["food_item_id"]
            rows.append(plan.listing_row | {"food_item_id": food_id})
        return rows

    @staticmethod
    def _entity_changes(planned: list[PlannedItem]) -> list[tuple[FoodItem | FoodVendorItem, dict[str, Any]]]:
        """更新與認領項目的食物欄位、廠商關聯欄位變更。"""
        changes: list[tuple[FoodItem | FoodVendorItem, dict[str, Any]]] = []
        for plan in planned:
            if plan.status not in (FoodImportStatus.UPDATED, FoodImportStatus.LINKED):
                continue
            if plan.food is not None and plan.changes:
                changes.append((plan.food, plan.changes))
            if plan.listing is not None and plan.listing_changes:
                changes.append((plan.listing, plan.listing_changes))
            changes.extend(plan.fork_changes)
        return changes

    @staticmethod
    def _build_result(planned: list[PlannedItem], *, dry_run: bool, created_ids: dict[int, int]) -> FoodImportResult:
        results = [
            FoodImportItemResult(
                index=p.index,
                vendor_product_code=p.item.vendor_product_code,
                name=p.item.name,
                status=p.status,
                reason=p.reason,
                food_item_id=created_ids.get(p.index) or (p.food.id if p.food else None),
                forks_updated=len(p.fork_changes),
            )
            for p in planned
        ]
        counts = {status: sum(1 for r in results if r.status is status) for status in FoodImportStatus}
        return FoodImportResult(
            dry_run=dry_run,
            created=counts[FoodImportStatus.CREATED],
            linked=counts[FoodImportStatus.LINKED],
            updated=counts[FoodImportStatus.UPDATED],
            skipped=counts[FoodImportStatus.SKIPPED],
            failed=counts[FoodImportStatus.FAILED],
            forks_updated=sum(r.forks_updated for r in results),
            items=results,
        )
