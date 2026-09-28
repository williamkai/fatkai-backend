# Store Module Access in JWT and Use a Redis Permission Epoch for Immediate Revocation

The User's enabled Module list (`active_modules`) and Role are embedded in the JWT access-token payload. On each request, the `require_module` guard reads them directly from the token without querying the database. When an administrator changes a User's Module, Role, or `is_active` state, `users.permission_epoch` increments and Redis key `permission_epoch:{user_id}` is updated. `get_current_user()` compares the JWT `perm_epoch` with the current version and rejects a mismatch. Refreshing does not make an old access token valid again.

**The two revocation mechanisms have distinct responsibilities**:

- **JTI blacklist** (`token_blacklist:{jti}`): invalidates one token after logout or refresh rotation without changing `permission_epoch`.
- **Permission epoch**: invalidates every token for that User carrying an old `perm_epoch` after an administrator changes permissions.

Validation uses cache-aside. A Redis hit reads only the cache. On a miss, the system performs a scalar primary-key lookup by `user_id` and fills the cache with `SETEX` using a two-hour TTL. A permission change first publishes a short 60-second fail-closed epoch before commit, then repairs the committed epoch with a monotonic Redis `SET` without TTL after commit. For a single-User permission change, post-commit repair failure makes the request fail visibly so the epoch sync incident can be retried and monitored.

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
