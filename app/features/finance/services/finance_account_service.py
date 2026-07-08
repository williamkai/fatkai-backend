from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.finance.models import FinanceAccount
from app.features.finance.repositories import FinanceAccountRepository, FinanceCreditCardSettingsRepository
from app.features.finance.schemas.account_schema import AccountCreate, AccountRead, AccountUpdate
from app.shared.base_schema import PageData
from app.shared.constants import FinanceAccountNature, FinanceAccountType

_LIABILITY_ACCOUNT_TYPES = frozenset({FinanceAccountType.CREDIT_CARD.value, FinanceAccountType.LOAN.value})


class FinanceAccountService:
    def __init__(
        self,
        session: AsyncSession,
        account_repo: FinanceAccountRepository,
        cc_settings_repo: FinanceCreditCardSettingsRepository,
    ) -> None:
        self.session = session
        self.account_repo = account_repo
        self.cc_settings_repo = cc_settings_repo

    async def create_account(self, user_id: int, obj_in: AccountCreate) -> AccountRead:
        """建立新帳戶，含信用卡設定 1:1 建立。"""
        if await self.account_repo.name_exists(user_id=user_id, name=obj_in.name):
            raise BusinessError(message=f"已有名稱為「{obj_in.name}」的帳戶")

        data = obj_in.model_dump(exclude={"credit_card_settings"})
        data["user_id"] = user_id
        data["account_nature"] = self._resolve_account_nature(data["account_type"])
        data["current_balance"] = data["initial_balance"]

        try:
            account = await self.account_repo.create(data)
        except IntegrityError as exc:
            raise BusinessError(message=f"已有名稱為「{obj_in.name}」的帳戶") from exc

        if obj_in.credit_card_settings:
            cc_data = obj_in.credit_card_settings.model_dump()
            await self._validate_default_payment_account(
                user_id,
                credit_card_account_id=account.id,
                default_payment_account_id=cc_data.get("default_payment_account_id"),
            )
            await self.cc_settings_repo.upsert_by_account_id(account.id, cc_data)

        await self.session.commit()
        account = await self.account_repo.get_by_user_and_id(user_id, account.id)
        if not account:
            raise NotFoundError(message="找不到該帳戶")
        return AccountRead.model_validate(account)

    async def list_accounts(self, user_id: int, page: int = 1, per_page: int = 50) -> PageData[AccountRead]:
        """分頁列出使用者的所有帳戶（含信用卡設定）。"""
        result = await self.account_repo.paginate_by_user(user_id=user_id, page=page, per_page=per_page)
        return PageData[AccountRead](
            items=[AccountRead.model_validate(a) for a in result.items],
            total=result.total,
            page=result.page,
            per_page=result.per_page,
            total_pages=result.total_pages,
        )

    async def get_account(self, user_id: int, account_id: int) -> AccountRead:
        """取得單一帳戶詳細資訊。"""
        account = await self._get_authorized_account(user_id, account_id)
        return AccountRead.model_validate(account)

    async def update_account(self, user_id: int, account_id: int, obj_in: AccountUpdate) -> AccountRead:
        """更新帳戶基本資訊與信用卡設定。"""
        account = await self._get_authorized_account(user_id, account_id)

        update_data = obj_in.model_dump(exclude_unset=True, exclude={"credit_card_settings"})

        if (
            "name" in update_data
            and update_data["name"] != account.name
            and await self.account_repo.name_exists(user_id=user_id, name=update_data["name"], exclude_id=account_id)
        ):
            raise BusinessError(message=f"已有名稱為「{update_data['name']}」的帳戶")

        if update_data:
            await self.account_repo.update(account_id, update_data)

        if "credit_card_settings" in obj_in.model_fields_set:
            if obj_in.credit_card_settings is None:
                settings = await self.cc_settings_repo.get_by_account_id(account_id)
                if settings:
                    await self.session.delete(settings)
            else:
                cc_data = obj_in.credit_card_settings.model_dump()
                await self._validate_default_payment_account(
                    user_id,
                    credit_card_account_id=account_id,
                    default_payment_account_id=cc_data.get("default_payment_account_id"),
                )
                await self.cc_settings_repo.upsert_by_account_id(account_id, cc_data)

        await self.session.commit()
        self.session.expire(account)
        updated = await self.account_repo.get_by_user_and_id(user_id, account_id)
        return AccountRead.model_validate(updated)

    async def delete_account(self, user_id: int, account_id: int) -> bool:
        """封存帳戶（軟刪除；帳戶下有交易時仍可封存，交易保留供歷史查詢）。
        注意：FinanceAccount.account_id 在 FinanceTransaction 上為 FK RESTRICT，
        必須封存而非硬刪除，否則有交易的帳戶會觸發 FK 約束錯誤。
        """
        account = await self._get_authorized_account(user_id, account_id)
        await self.account_repo.soft_delete(account.id)
        await self.session.commit()
        return True

    async def get_all_accounts_map(self, user_id: int) -> dict[int, FinanceAccount]:
        """Dashboard 用：取得使用者所有帳戶，以 id 為鍵的 dict。"""
        accounts = await self.account_repo.list_by_user(user_id=user_id)
        return {a.id: a for a in accounts}

    async def get_accounts_sequence(self, user_id: int) -> Sequence[FinanceAccount]:
        """Dashboard 用：直接回傳 ORM 序列。"""
        return await self.account_repo.list_by_user(user_id=user_id)

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_authorized_account(self, user_id: int, account_id: int) -> FinanceAccount:
        """取得帳戶並驗證所有權（IDOR 防護）。"""
        account = await self.account_repo.get_by_user_and_id(user_id=user_id, account_id=account_id)
        if not account:
            raise NotFoundError(message="找不到該帳戶")
        return account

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
        payment_account = await self.account_repo.get_by_user_and_id(user_id, default_payment_account_id)
        if not payment_account:
            raise NotFoundError(message="找不到預設繳款帳戶")

    @staticmethod
    def _resolve_account_nature(account_type: str) -> str:
        """依帳戶類型決定 account_nature（credit_card / loan 為負債，其餘為資產）。"""
        if account_type in _LIABILITY_ACCOUNT_TYPES:
            return FinanceAccountNature.LIABILITY.value
        return FinanceAccountNature.ASSET.value
