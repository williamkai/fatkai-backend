"""Notification feature 的長度上限常數。"""

PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH = 500
PUSH_SUBSCRIPTION_KEY_MAX_LENGTH = 255
PUSH_SUBSCRIPTION_USER_AGENT_MAX_LENGTH = 255

PUSH_SUBSCRIPTIONS_MAX_PER_USER = 10
"""單一使用者最多保留的訂閱數（裝置數）；超過時淘汰最舊的，避免訂閱數放大對外推播請求（S16）。"""

# 瀏覽器 Web Push 服務的網域白名單（含子網域）；endpoint 由客戶端提供，伺服器之後會主動對它發 POST，
# 不限制就能被指向內網位址造成 SSRF（M-B18-02）。新增瀏覽器支援時在此補網域。
PUSH_SERVICE_HOST_SUFFIXES: tuple[str, ...] = (
    "fcm.googleapis.com",  # Chrome／Edge（Android）／Opera／Samsung Internet
    "android.googleapis.com",  # 舊版 GCM endpoint
    "push.services.mozilla.com",  # Firefox
    "push.apple.com",  # Safari
    "notify.windows.com",  # Edge（Windows WNS）
)
