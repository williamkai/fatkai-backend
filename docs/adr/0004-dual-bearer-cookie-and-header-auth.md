# 認證支援雙模：Cookie（Web）與 Authorization Header（Android）

`OAuth2DualBearer` 在每次請求中依序嘗試：1) `access_token` Cookie，2) `Authorization: Bearer` header，3) 若只有 `refresh_token` Cookie 則回應換證錯誤。Web 客戶端只使用 Cookie，Android App 只使用 header，兩者互不衝突。

選擇 Cookie-first 而非 Header-first 是因為 Web App 為主要使用情境，且 Cookie 的 `HttpOnly` 屬性提供 XSS 防護；Android App 無法操作 HTTP Cookie，因此 fallback 到 header。未來若只服務 mobile，可移除 Cookie 邏輯；若只服務 Web，可移除 header 邏輯。

## Consequences

- 所有受保護 endpoint 無需修改，雙模透明地在 DI 層處理
- `refresh_token` 的 Cookie 存在但 `access_token` Cookie 不存在時，視為 Web 端 token 過期（而非未認證），給予明確的換證提示
