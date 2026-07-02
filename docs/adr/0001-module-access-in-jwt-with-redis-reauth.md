# Module 存取狀態放入 JWT，搭配 Redis permission epoch 實現即時撤銷

使用者的已啟用 Module 清單（`active_modules`）與角色嵌入 JWT access token 的 payload，每次請求由 `require_module` guard 直接從 token 讀取，不查 DB。當管理員變更使用者的 Module、Role 或 `is_active` 後，`users.permission_epoch` 遞增並寫入 Redis `permission_epoch:{user_id}`；`get_current_user()` 比對 JWT 的 `perm_epoch` 與當前版本，不符則拒絕。舊 access token 不因 refresh 而恢復有效。

**兩層撤銷機制（不可互換）**：
- **JTI 黑名單**（`token_blacklist:{jti}`）：logout 或 refresh 輪轉後作廢單一張 token；不變更 `permission_epoch`。
- **permission epoch**：管理員變更權限後作廢該使用者所有舊 `perm_epoch` token。

驗證時採 Cache-Aside：Redis hit 只讀快取；miss 時以 `user_id` PK scalar 查 DB 並 `SETEX` 回填（TTL 2 小時）。權限變更 bump 後以 `SET` 覆寫 Redis（無 TTL）。

選擇此方案而非「每次 request 查 DB」的原因：每個 API 端點都需要驗證模組存取，若查 DB 則所有 feature 的 endpoint 都必須引入 user 表查詢，形成跨 feature 的水平耦合，且增加每次請求的 DB 負擔。Redis epoch 快取的讀取成本遠低於 DB JOIN，且仍保證即時撤銷效果。

## Considered Options

- **每次請求查 DB**：最簡單，但每個 endpoint 都要 join user 表，效能差且產生跨 feature 耦合。
- **JWT + Redis permission epoch（採用）**：無 DB 查詢的模組驗證（多數請求 Redis hit），即時撤銷由 epoch 比對保障。
- **Redis cache user permissions**：每次查 Redis 而非 DB，但仍需維護快取一致性，複雜度相當，不如直接放 JWT 省事。
- **permission_reauth boolean flag（已廢棄）**：refresh 會清除 flag，導致舊 access token 恢復有效（H-02）。
- **僅用 epoch、移除 JTI 黑名單（不採用）**：logout 無法立即作廢單張 access token，除非 bump epoch 踢掉全裝置。
