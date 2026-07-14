# Store Module Access in JWT and Use a Redis Permission Epoch for Immediate Revocation

The User's enabled Module list (`active_modules`) and Role are embedded in the JWT access-token payload. On each request, the `require_module` guard reads them directly from the token without querying the database. When an administrator changes a User's Module, Role, or `is_active` state, `users.permission_epoch` increments and Redis key `permission_epoch:{user_id}` is updated. `get_current_user()` compares the JWT `perm_epoch` with the current version and rejects a mismatch. Refreshing does not make an old access token valid again.

**The two revocation mechanisms have distinct responsibilities**:

- **JTI blacklist** (`token_blacklist:{jti}`): invalidates one token after logout or refresh rotation without changing `permission_epoch`.
- **Permission epoch**: invalidates every token for that User carrying an old `perm_epoch` after an administrator changes permissions.

Validation uses cache-aside. A Redis hit reads only the cache. On a miss, the system performs a scalar primary-key lookup by `user_id` and fills the cache with `SETEX` using a two-hour TTL. A permission bump overwrites Redis with `SET` and no TTL.

This design avoids querying the database on every request. Every API endpoint needs Module access validation, so a database lookup would force every feature endpoint to depend on the User table and add database load to every request. A Redis epoch lookup costs much less than a database JOIN while still providing immediate revocation.

## Considered Options

- **Query the database on every request**: simplest, but every endpoint must join the User table, which adds cross-feature coupling and poor performance.
- **JWT plus Redis permission epoch (chosen)**: validates Modules without a database query on most requests and guarantees immediate revocation through epoch comparison.
- **Cache User permissions in Redis**: avoids the database but still requires cache-consistency management and is no simpler than storing the values in the JWT.
- **`permission_reauth` boolean flag (retired)**: refresh cleared the flag and incorrectly made an old access token valid again (H-02).
- **Use only an epoch and remove the JTI blacklist (rejected)**: logout could not immediately invalidate one access token without bumping the epoch and signing out every device.
