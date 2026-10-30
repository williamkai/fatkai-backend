from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, FinanceAccountArchivedError, NotFoundError
from app.features.finance.models import FinanceAccount
from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceCreditCardSettingsRepository,
    FinanceGoalRepository,
)
from app.features.finance.schemas.account_schema import (
    AccountBriefRead,
    AccountCreate,
    AccountRead,
    AccountSyncParams,
    AccountSyncRead,
    AccountUpdate,
)
from app.features.finance.utils.account_hierarchy import compute_family_balance, sum_children_balance
from app.shared.base_schema import PageData
from app.shared.constants import FinanceAccountNature, FinanceAccountType
from app.utils.date_utils import now_utc

_LIABILITY_ACCOUNT_TYPES = frozenset({FinanceAccountType.CREDIT_CARD.value, FinanceAccountType.LOAN.value})


class FinanceAccountService:
    def __init__(
        self,
        session: AsyncSession,
        account_repo: FinanceAccountRepository,
        cc_settings_repo: FinanceCreditCardSettingsRepository,
        goal_repo: FinanceGoalRepository,
    ) -> None:
        self.session = session
        self.account_repo = account_repo
        self.cc_settings_repo = cc_settings_repo
        self.goal_repo = goal_repo

    async def create_account(self, user_id: int, obj_in: AccountCreate) -> AccountRead:
        """建立新帳戶，含信用卡設定 1:1 建立；子帳戶餘額須為 0，撥款請另建 transfer。"""
        account = await self._create_account_uncommitted(user_id, obj_in)
        # 重送已封存帳戶的建立請求時回傳該 tombstone，維持封存、不復活
        refreshed = await self.account_repo.get_by_user_and_id_including_archived(user_id, account.id)
        if not refreshed:
            raise NotFoundError(message="找不到該帳戶")
        result = await self._to_read(user_id, refreshed)
        await self.session.commit()
        return result

    async def list_accounts(self, user_id: int, page: int = 1, per_page: int = 50) -> PageData[AccountRead]:
        """分頁列出使用者的所有帳戶（含信用卡設定）。"""
        result = await self.account_repo.paginate_by_user(user_id=user_id, page=page, per_page=per_page)
        items = await self._to_reads(user_id, result.items)
        return PageData.from_pagination(result, items)

    async def get_account(self, user_id: int, account_id: int) -> AccountRead:
        """取得單一帳戶詳細資訊。"""
        account = await self._get_authorized_account(user_id, account_id)
        return await self._to_read(user_id, account)

    async def sync_accounts(self, user_id: int, params: AccountSyncParams) -> PageData[AccountSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動帳戶（含已刪除），供裝置分頁追上伺服器狀態。
        v1 Local-Only 不支援帳戶階層，這裡故意不重算 is_leaf/family_balance/children
        （比照 _build_read），本地鏡像也不會使用這幾個欄位。"""
        page_data_models = await self.account_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_data_models,
            [AccountSyncRead.model_validate(m) for m in page_data_models.items],
        )

    async def update_account(self, user_id: int, account_id: int, obj_in: AccountUpdate) -> AccountRead:
        """更新帳戶基本資訊與信用卡設定；先鎖定未封存 row，避免並行 Close 後仍寫入 archive row。"""
        account = await self._get_authorized_account_for_update(user_id, account_id)

        update_data: dict[str, Any] = obj_in.model_dump(exclude_unset=True, exclude={"credit_card_settings"})

        if (
            "name" in update_data
            and update_data["name"] != account.name
            and await self.account_repo.name_exists(user_id=user_id, name=update_data["name"], exclude_id=account_id)
        ):
            raise ConflictError(message=self._duplicate_name_message(update_data["name"]))

        # 可預判的 credit_card_settings 驗證放在第一筆寫入前（preflight-before-write），無效請求不寫入 Account。
        await self._preflight_credit_card_settings_update(user_id, account, account_id, obj_in)

        # 只改 credit_card_settings 時 update_data 會是空字典；明確 touch updated_at，
        # 否則 PWA 同步游標偵測不到這次異動。
        if not update_data and "credit_card_settings" in obj_in.model_fields_set:
            update_data = {"updated_at": now_utc()}

        if update_data:
            try:
                await self.account_repo.update(account_id, update_data)
            except DatabaseError as db_err:
                if isinstance(db_err.__cause__, IntegrityError) and "name" in update_data:
                    raise ConflictError(message=self._duplicate_name_message(update_data["name"])) from db_err
                raise

        if "credit_card_settings" in obj_in.model_fields_set:
            if obj_in.credit_card_settings is None:
                await self.cc_settings_repo.delete_by_account_id(account_id)
            else:
                # 只寫入請求有提供的欄位：漏送的欄位維持原值，明確送 null 才清除該欄位（PWA mirror 可能缺欄位）
                cc_data = obj_in.credit_card_settings.model_dump(exclude_unset=True)
                await self.cc_settings_repo.upsert_by_account_id(account_id, cc_data)

        self.session.expire(account)
        updated = await self.account_repo.get_by_user_and_id_including_archived(user_id, account_id)
        if updated is None:
            raise NotFoundError(message="找不到該帳戶")
        result = await self._to_read(user_id, updated)
        await self.session.commit()
        return result

    async def reactivate_account(self, user_id: int, account_id: int) -> AccountRead:
        """明確重新啟用已封存Account；不自動恢復歷史Goal。"""
        candidate = await self.account_repo.get_by_user_and_id_including_archived(user_id, account_id)
        if candidate is None:
            raise NotFoundError(message="找不到該帳戶")
        account_ids = [account_id, *([candidate.parent_id] if candidate.parent_id is not None else [])]
        locked = await self.account_repo.lock_accounts_including_archived_for_update_ordered(user_id, account_ids)
        account = locked.get(account_id)
        if account is None:
            raise NotFoundError(message="找不到該帳戶")
        if account.deleted_at is None:
            raise ConflictError(message="此帳戶目前未封存")
        if account.parent_id is not None:
            parent = locked.get(account.parent_id)
            if parent is None or parent.deleted_at is not None:
                raise ConflictError(message="請先重新啟用此帳戶的父帳戶")
            # 比照建立子帳：父帳已綁未封存 Goal 時，恢復子帳會讓 Goal 綁在容器帳戶上
            if await self.goal_repo.exists_non_archived_for_linked_account(user_id, parent.id):
                raise ConflictError(message="父帳戶已有未封存的財務目標，請先封存目標後再重新啟用子帳戶")
        if await self.account_repo.name_exists(user_id, account.name, exclude_id=account.id):
            raise ConflictError(message=self._duplicate_name_message(account.name))
        try:
            await self.account_repo.update_instance(account, {"deleted_at": None})
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=self._duplicate_name_message(account.name)) from db_err
            raise
        reactivated = await self.account_repo.get_by_user_and_id(user_id, account_id)
        if reactivated is None:
            raise NotFoundError(message="找不到該帳戶")
        result = await self._to_read(user_id, reactivated)
        await self.session.commit()
        return result

    async def list_account_reads(self, user_id: int) -> list[AccountRead]:
        """列出所有帳戶並附帶父子階層欄位。單一query取得完整清單後於記憶體中組出parent／children關係，
        避免對parent與children分別SELECT時，並行寫入（如partition／transfer）夾在兩次查詢之間造成
        family_balance組合出不存在的數字。"""
        accounts = await self.account_repo.list_by_user(user_id=user_id)
        children_map: dict[int, list[FinanceAccount]] = {}
        container_parent_ids: set[int] = set()
        for account in accounts:
            if account.parent_id is not None:
                children_map.setdefault(account.parent_id, []).append(account)
                container_parent_ids.add(account.parent_id)
        return [self._build_read(account, children_map, frozenset(container_parent_ids)) for account in accounts]

    async def get_owned_account(self, user_id: int, account_id: int) -> FinanceAccount:
        """取得帳戶 ORM 並驗證所有權；供 Use Case 讀取關聯帳戶（找不到或非本人皆 404）。"""
        return await self._get_authorized_account(user_id, account_id)

    async def prepare_close_uncommitted(
        self, user_id: int, account_id: int, transfer_to_account_id: int | None
    ) -> FinanceAccount:
        """封存前置：驗證所有權後，依父帳與轉入帳戶鎖定完整 close graph 並確認可封存；不 commit。

        鎖定順序與重驗屬於 Service 的不變量，Use Case 只透過此入口取得已鎖定的帳戶。"""
        candidate = await self._get_authorized_account(user_id, account_id)
        related_account_ids = [value for value in (candidate.parent_id, transfer_to_account_id) if value is not None]
        return await self._assert_account_closeable(user_id, account_id, related_account_ids=related_account_ids)

    async def prepare_child_create_uncommitted(self, user_id: int, parent_id: int) -> FinanceAccount:
        """建立子帳前置：鎖定並驗證父帳資格；不 commit。"""
        return await self._validate_parent_for_child_create(user_id, parent_id)

    async def _create_account_uncommitted(self, user_id: int, obj_in: AccountCreate) -> FinanceAccount:
        """建立帳戶（含信用卡設定）；僅 flush，不 commit。供多步驟 Use Case 組合。"""
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        # 必須排在 name_exists 之前——否則同一筆重送會被誤判成「名稱重複」。
        existing = await self.account_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return existing

        parent: FinanceAccount | None = None
        if obj_in.parent_id is not None:
            parent = await self._validate_parent_for_child_create(user_id, obj_in.parent_id)
            # 已持有父帳 row lock：同 key 的並行重送可能在等鎖期間由另一請求建立並 commit，
            # 須在 name_exists 預檢前再查一次，否則會把重送誤判成「名稱重複」。
            raced_before_insert = await self.account_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
            if raced_before_insert:
                return raced_before_insert

        if await self.account_repo.name_exists(user_id=user_id, name=obj_in.name):
            raise ConflictError(message=self._duplicate_name_message(obj_in.name))

        # 預設繳款帳戶 owner 驗證放在第一筆寫入前；新帳戶尚無 id，不可能指向自己。
        if obj_in.credit_card_settings and obj_in.credit_card_settings.default_payment_account_id is not None:
            await self._get_authorized_account(user_id, obj_in.credit_card_settings.default_payment_account_id)

        data = self._build_account_create_data(user_id, obj_in, parent)

        try:
            async with self.session.begin_nested():
                account = await self.account_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # race：可能是 client_uuid 被併發請求搶先建立，也可能是同名帳戶唯一約束。
                # 先以 client_uuid 回查，能找到就代表是前者，冪等回傳既有資源。
                raced = await self.account_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return raced
                raise ConflictError(message=self._duplicate_name_message(obj_in.name)) from db_err
            raise

        if obj_in.credit_card_settings:
            cc_data = obj_in.credit_card_settings.model_dump()
            await self.cc_settings_repo.upsert_by_account_id(account.id, cc_data)

        return account

    async def _assert_account_closeable(
        self,
        user_id: int,
        account_id: int,
        related_account_ids: list[int] | None = None,
    ) -> FinanceAccount:
        """鎖定完整close graph後重驗授權與未封存子帳。"""
        account_ids = [account_id, *(related_account_ids or [])]
        locked = await self.account_repo.lock_accounts_for_update_ordered(user_id, account_ids)
        account = locked.get(account_id)
        if account is None:
            raise NotFoundError(message="找不到該帳戶")
        if set(account_ids).difference(locked):
            # 主帳戶本身已確認存在（上面已檢查），這裡缺漏的必為 related_account_ids 內的關聯
            # 帳戶；比照 Transaction 寫入路徑的 _assert_complete_account_graph，缺漏或已封存的
            # 關聯參與者一律回單一 typed 409（known-design §346），不與「主帳戶找不到」的 404 混淆。
            raise FinanceAccountArchivedError()
        child_count = await self.account_repo.count_active_children(user_id, account_id)
        if child_count > 0:
            raise BusinessError(message="此帳戶仍有子帳戶，請先封存子帳戶後再封存父帳戶")
        return account

    async def _soft_delete_account_uncommitted(self, account_id: int) -> None:
        """軟刪除帳戶；僅 flush，不 commit。供多步驟 Use Case 組合。"""
        await self.account_repo.soft_delete(account_id)

    async def _get_authorized_account(self, user_id: int, account_id: int) -> FinanceAccount:
        """取得帳戶並驗證所有權（IDOR 防護）。"""
        account = await self.account_repo.get_by_user_and_id(user_id=user_id, account_id=account_id)
        if not account:
            raise NotFoundError(message="找不到該帳戶")
        return account

    async def _get_authorized_account_for_update(self, user_id: int, account_id: int) -> FinanceAccount:
        """取得未封存帳戶並鎖定資料列；並行 Close 勝出時，此鎖會讓查詢直接看不到該 row 而回 404。"""
        account = await self.account_repo.get_by_user_and_id_for_update(user_id, account_id)
        if not account:
            raise NotFoundError(message="找不到該帳戶")
        return account

    async def _validate_parent_for_child_create(self, user_id: int, parent_id: int) -> FinanceAccount:
        """建立子帳前驗證父帳資格。"""
        parent = await self.account_repo.get_by_user_and_id_for_update(user_id, parent_id)
        if not parent:
            raise NotFoundError(message="找不到父層帳戶")
        if parent.parent_id is not None:
            raise BusinessError(message="僅支援一層子帳戶，不可在子帳下再建子帳")
        if parent.account_type in _LIABILITY_ACCOUNT_TYPES:
            raise BusinessError(message="信用卡／貸款帳戶不支援建立子帳戶")
        if await self.goal_repo.exists_non_archived_for_linked_account(user_id, parent_id):
            raise BusinessError(message="此帳戶已有未封存的財務目標，無法再建立子帳戶")
        return parent

    async def _preflight_credit_card_settings_update(
        self,
        user_id: int,
        account: FinanceAccount,
        account_id: int,
        obj_in: AccountUpdate,
    ) -> None:
        """更新前預檢 credit_card_settings：僅信用卡可提供、預設繳款帳戶 owner／非自身；不寫入。"""
        if "credit_card_settings" not in obj_in.model_fields_set or obj_in.credit_card_settings is None:
            return
        if account.account_type != FinanceAccountType.CREDIT_CARD.value:
            raise BusinessError(message="僅信用卡帳戶可提供 credit_card_settings")
        cc_data = obj_in.credit_card_settings.model_dump(exclude_unset=True)
        await self._validate_default_payment_account(
            user_id,
            credit_card_account_id=account_id,
            default_payment_account_id=cc_data.get("default_payment_account_id"),
        )

    async def _validate_default_payment_account(
        self,
        user_id: int,
        *,
        credit_card_account_id: int,
        default_payment_account_id: int | None,
    ) -> None:
        """驗證預設繳款帳戶屬於同一使用者且不可指向信用卡本身。"""
        if default_payment_account_id is None:
            return
        if default_payment_account_id == credit_card_account_id:
            raise BusinessError(message="預設繳款帳戶不可為信用卡本身")
        await self._get_authorized_account(user_id, default_payment_account_id)

    async def _to_reads(self, user_id: int, accounts: Sequence[FinanceAccount]) -> list[AccountRead]:
        if not accounts:
            return []
        parent_ids = [a.id for a in accounts]
        children_map = await self.account_repo.list_children_by_parent_ids(user_id, parent_ids)
        container_parent_ids = await self.account_repo.parent_ids_with_children(user_id)
        return [self._build_read(account, children_map, container_parent_ids) for account in accounts]

    async def _to_read(self, user_id: int, account: FinanceAccount) -> AccountRead:
        children_map = await self.account_repo.list_children_by_parent_ids(user_id, [account.id])
        container_parent_ids = await self.account_repo.parent_ids_with_children(user_id)
        return self._build_read(account, children_map, container_parent_ids)

    @staticmethod
    def _build_read(
        account: FinanceAccount,
        children_map: dict[int, list[FinanceAccount]],
        container_parent_ids: frozenset[int],
    ) -> AccountRead:
        children = children_map.get(account.id, [])
        children_sum = sum_children_balance(children)
        family = compute_family_balance(account, children)
        is_leaf = account.id not in container_parent_ids
        read = AccountRead.model_validate(account)
        return read.model_copy(
            update={
                "parent_id": account.parent_id,
                "is_leaf": is_leaf,
                "is_bookable": True,
                "children_balance_sum": children_sum,
                "family_balance": family,
                "children": [AccountBriefRead.model_validate(c) for c in children],
            }
        )

    @classmethod
    def _build_account_create_data(
        cls,
        user_id: int,
        obj_in: AccountCreate,
        parent: FinanceAccount | None,
    ) -> dict[str, Any]:
        """組裝建立資料：子帳沿用父帳類型／性質／幣別且餘額為 0；頂層依類型決定性質。"""
        data = obj_in.model_dump(exclude={"credit_card_settings"})
        data["user_id"] = user_id
        if parent is not None:
            data["account_type"] = parent.account_type
            data["account_nature"] = parent.account_nature
            data["currency"] = parent.currency
            data["initial_balance"] = Decimal("0")
            data["current_balance"] = Decimal("0")
        else:
            data["account_nature"] = cls._resolve_account_nature(data["account_type"])
            data["current_balance"] = data["initial_balance"]

        if obj_in.credit_card_settings is not None:
            if data["account_type"] != FinanceAccountType.CREDIT_CARD.value:
                raise BusinessError(message="僅信用卡帳戶可提供 credit_card_settings")
            if obj_in.parent_id is not None:
                raise BusinessError(message="子帳戶不支援信用卡設定")
        return data

    @staticmethod
    def _duplicate_name_message(name: str) -> str:
        return f"已有名稱為「{name}」的帳戶"

    @staticmethod
    def _resolve_account_nature(account_type: str) -> str:
        """依帳戶類型決定 account_nature（credit_card / loan 為負債，其餘為資產）。"""
        if account_type in _LIABILITY_ACCOUNT_TYPES:
            return FinanceAccountNature.LIABILITY.value
        return FinanceAccountNature.ASSET.value
