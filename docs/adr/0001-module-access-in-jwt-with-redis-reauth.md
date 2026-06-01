# Module 存取狀態放入 JWT，搭配 Redis 換證 flag 實現即時撤銷

使用者的已啟用 Module 清單（`active_modules`）嵌入 JWT access token 的 payload，每次請求由 `require_module` guard 直接從 token 讀取，不查 DB。當管理員變更使用者的 Module 或 Role 後，在 Redis 設下 `permission_reauth:{user_uuid}` flag；使用者下一個請求時 `get_current_user()` 偵測到 flag，立即拒絕並要求重新換證，換證時清除 flag 並簽發帶有最新 `active_modules` 的新 token。

選擇此方案而非「每次 request 查 DB」的原因：每個 API 端點都需要驗證模組存取，若查 DB 則所有 feature 的 endpoint 都必須引入 user 表查詢，形成跨 feature 的水平耦合，且增加每次請求的 DB 負擔。Redis flag 的讀取成本遠低於 DB JOIN，且仍保證即時撤銷效果。

## Considered Options

- **每次請求查 DB**：最簡單，但每個 endpoint 都要 join user 表，效能差且產生跨 feature 耦合。
- **JWT + Redis reauth flag（採用）**：無 DB 查詢的模組驗證，即時撤銷由 Redis flag 保障。
- **Redis cache user permissions**：每次查 Redis 而非 DB，但仍需維護快取一致性，複雜度相當，不如直接放 JWT 省事。
