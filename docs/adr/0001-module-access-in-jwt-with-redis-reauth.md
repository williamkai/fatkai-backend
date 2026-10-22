# Store Module Access in JWT and Use a Redis Permission Epoch for Immediate Revocation

The User's enabled Module list (`active_modules`) and Role are embedded in the JWT access-token payload. On each request, the `require_module` guard reads them directly from the token without querying the database. When an administrator changes a User's Module, Role, or `is_active` state, `users.permission_epoch` increments and Redis key `permission_epoch:{user_id}` is updated. `get_current_user()` compares the JWT `perm_epoch` with the current version and rejects a mismatch. Refreshing does not make an old access token valid again.

**The two revocation mechanisms have distinct responsibilities**:

- **JTI blacklist** (`token_blacklist:{jti}`): invalidates one token after logout or refresh rotation without changing `permission_epoch`.
- **Permission epoch**: invalidates every token for that User carrying an old `perm_epoch` after an administrator changes permissions.

驗證採用 Cache-Aside：Redis 命中時只讀快取；未命中時，以 `user_id` 做 scalar primary-key lookup，再用 `SET ... NX EX` 回填兩小時 TTL。`NX` 避免較舊的 DB 讀取覆寫另一個請求剛發布的新 epoch；若未寫入成功，重讀 Redis 並取 DB／快取兩者較大值（快取已消失時回傳剛讀取的 DB 值）。權限變更在 commit 前先發布短效 60 秒的 fail-closed epoch，commit 後再以單調遞增、無 TTL 的 Redis 寫入修復，若值相同則以 `PERSIST` 移除短 TTL。單一 User 的 commit 後修復失敗會明確回報錯誤，讓維運者重試與監控；實作見 `PermissionEpochService.get_current_for_validation` 與 `_LUA_MAX_SET`。

批次 Module 授權是例外：整批提交後，單一 User 的 `repair_epoch` 失敗只記錄警告，仍繼續修復其餘 User 並回傳已提交的結果。失敗者的短效預發布 epoch 最多保留 60 秒；到期後驗證流程會透過 Cache-Aside 讀回資料庫的實際 epoch。這避免已成功提交的批次對管理員顯示為整批失敗；見 `app/use_cases/admin/admin_permission_change_use_case.py::_commit_bulk_with_epochs`。

This design avoids querying the database on every request. Every API endpoint needs Module access validation, so a database lookup would force every feature endpoint to depend on the User table and add database load to every request. A Redis epoch lookup costs much less than a database JOIN while still providing immediate revocation.

## Global Module availability

Per-User access stays in the JWT. Whether a Module is globally enabled is a separate check added by [ADR-0010](0010-global-module-kill-switch-in-redis.md): `require_module` reads a Redis set of disabled Module codes after the claim check, and `DELETE /admin/modules/{id}` no longer exists.

## Considered Options

- **Query the database on every request**: simplest, but every endpoint must join the User table, which adds cross-feature coupling and poor performance.
- **JWT plus Redis permission epoch (chosen)**: validates Modules without a database query on most requests and guarantees immediate revocation through epoch comparison.
- **Cache User permissions in Redis**: avoids the database but still requires cache-consistency management and is no simpler than storing the values in the JWT.
- **`permission_reauth` boolean flag (retired)**: refresh cleared the flag and incorrectly made an old access token valid again (H-02).
- **Use only an epoch and remove the JTI blacklist (rejected)**: logout could not immediately invalidate one access token without bumping the epoch and signing out every device.
