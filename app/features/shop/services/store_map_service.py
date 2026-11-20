import secrets
from typing import cast
from urllib.parse import urlencode
from uuid import uuid4

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.exceptions import RedisUnavailableError, ServiceUnavailableError, StoreMapSessionNotFoundError
from app.features.shop.constants import (
    STORE_MAP_ERROR_INVALID_SESSION,
    STORE_MAP_ERROR_PARAM,
    STORE_MAP_KEY_PREFIX,
    STORE_MAP_RESULT_PARAM,
    STORE_MAP_RETURN_PATH,
    STORE_MAP_SESSION_TTL,
)
from app.features.shop.schemas.store_map_schema import (
    SelectedStoreRead,
    StoreMapCallbackForm,
    StoreMapSessionRead,
    StoreMapState,
)
from app.integrations.ecpay.logistics import ECPayLogisticsClient
from app.integrations.ecpay.schemas import StoreMapCallback
from app.shared.constants import ConvenienceStoreBrand

_SAVE_SELECTION = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2], 'KEEPTTL')
return 1
"""
_CONSUME_SELECTION = """
local value = redis.call('GET', KEYS[1])
if not value then return false end
local state = cjson.decode(value)
if state.user_id ~= tonumber(ARGV[1]) or state.selected_store == cjson.null then return false end
redis.call('DEL', KEYS[1])
return cjson.encode(state.selected_store)
"""


class StoreMapService:
    def __init__(self, redis: Redis, ecpay_logistics: ECPayLogisticsClient) -> None:
        self.redis = redis
        self.ecpay_logistics = ecpay_logistics

    async def create_session(self, user_id: int, store_brand: ConvenienceStoreBrand) -> StoreMapSessionRead:
        token, trade_no = secrets.token_urlsafe(15), uuid4().hex[:20]
        form = self.ecpay_logistics.build_store_map_form(
            store_brand=store_brand,
            trade_no=trade_no,
            reply_url=f"{str(settings.SERVER.base_url).rstrip('/')}{settings.API_V1_STR}/shop/store-map/callback",
            extra_data=token,
        )
        state = StoreMapState(
            user_id=user_id,
            store_brand=store_brand,
            merchant_id=form.fields.MerchantID,
            trade_no=trade_no,
            sub_type=form.fields.LogisticsSubType,
        )
        try:
            saved = await self.redis.set(
                f"{STORE_MAP_KEY_PREFIX}{token}", state.model_dump_json(), ex=STORE_MAP_SESSION_TTL, nx=True
            )
        except RedisError as error:
            raise RedisUnavailableError() from error
        if not saved:
            raise ServiceUnavailableError(message="無法建立門市選擇，請重試")
        return StoreMapSessionRead(token=token, action_url=form.action_url, fields=form.fields)

    async def handle_callback(self, form: StoreMapCallbackForm) -> str:
        """回傳瀏覽器要被導向的前端網址；欄位不合格或 session 無效一律帶錯誤旗標導回。"""
        try:
            callback = self.ecpay_logistics.parse_store_map_callback(form.model_dump())
            return await self._save_selection(callback)
        except ValidationError, StoreMapSessionNotFoundError:
            return self._redirect_url()

    async def consume_selection(self, user_id: int, token: str) -> SelectedStoreRead:
        try:
            selected = await self.redis.eval(_CONSUME_SELECTION, 1, f"{STORE_MAP_KEY_PREFIX}{token}", user_id)
        except RedisError as error:
            raise RedisUnavailableError() from error
        if not selected:
            raise StoreMapSessionNotFoundError()
        return SelectedStoreRead.model_validate_json(selected)

    async def _save_selection(self, callback: StoreMapCallback) -> str:
        key = f"{STORE_MAP_KEY_PREFIX}{callback.ExtraData}"
        try:
            raw = cast("str | None", await self.redis.get(key))
            if raw is None:
                raise StoreMapSessionNotFoundError()
            state = StoreMapState.model_validate_json(raw)
            self._validate_callback(state, callback)
            state.selected_store = SelectedStoreRead(
                store_brand=state.store_brand,
                store_id=callback.CVSStoreID,
                store_name=callback.CVSStoreName,
                store_address=callback.CVSAddress,
            )
            saved = await self.redis.eval(_SAVE_SELECTION, 1, key, raw, state.model_dump_json())
        except RedisError as error:
            raise RedisUnavailableError() from error
        if not saved:
            raise StoreMapSessionNotFoundError()
        return self._redirect_url(token=callback.ExtraData)

    @staticmethod
    def _redirect_url(*, token: str | None = None) -> str:
        query = {STORE_MAP_RESULT_PARAM: token} if token else {STORE_MAP_ERROR_PARAM: STORE_MAP_ERROR_INVALID_SESSION}
        return f"{str(settings.FRONTEND_URL).rstrip('/')}{STORE_MAP_RETURN_PATH}?{urlencode(query)}"

    @staticmethod
    def _validate_callback(state: StoreMapState, callback: StoreMapCallback) -> None:
        if state.selected_store is not None or (
            callback.MerchantID,
            callback.MerchantTradeNo,
            callback.LogisticsSubType,
        ) != (state.merchant_id, state.trade_no, state.sub_type):
            raise StoreMapSessionNotFoundError()
