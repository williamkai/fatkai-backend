# Store Module Access in JWT and Use a Redis Permission Epoch for Immediate Revocation

The User's enabled Module list (`active_modules`) and Role are embedded in the JWT access-token payload. On each request, the `require_module` guard reads them directly from the token without querying the database. When an administrator changes a User's Module, Role, or `is_active` state, `users.permission_epoch` increments and Redis key `permission_epoch:{user_id}` is updated. `get_current_user()` compares the JWT `perm_epoch` with the current version and rejects a mismatch. Refreshing does not make an old access token valid again.

**The two revocation mechanisms have distinct responsibilities**:

- **JTI blacklist** (`token_blacklist:{jti}`): invalidates one token after logout or refresh rotation without changing `permission_epoch`.
- **Permission epoch**: invalidates every token for that User carrying an old `perm_epoch` after an administrator changes permissions.

Validation uses cache-aside. A Redis hit reads only the cache. On a miss, the system performs a scalar primary-key lookup by `user_id` and fills the cache with `SETEX` using a two-hour TTL. A permission change first publishes a short 60-second fail-closed epoch before commit, then repairs the committed epoch with a monotonic Redis `SET` without TTL after commit. For a single-User permission change, post-commit repair failure makes the request fail visibly so the epoch sync incident can be retried and monitored.

批次 Module 授權是例外：整批提交後，單一 User 的 `repair_epoch` 失敗只記錄警告，仍繼續修復其餘 User 並回傳已提交的結果。失敗者的短效預發布 epoch 最多保留 60 秒；到期後驗證流程會透過 Cache-Aside 讀回資料庫的實際 epoch。這避免已成功提交的批次對管理員顯示為整批失敗；見 `app/use_cases/admin/admin_permission_change_use_case.py::_commit_bulk_with_epochs`。

This design avoids querying the database on every request. Every API endpoint needs Module access validation, so a database lookup would force every feature endpoint to depend on the User table and add database load to every request. A Redis epoch lookup costs much less than a database JOIN while still providing immediate revocation.

## SystemModule deletion exception

`DELETE /admin/modules/{id}` 刻意不立即撤銷已簽發 access token 中的
`active_modules` claim。刪除 Module 會移除 database catalog row 並 cascade
刪除 `UserModuleAccess` rows，但 runtime Module guard 只檢查已簽章的 token
claim。因此在目前 60 分鐘 access-token 有效期內，刪除前已取得該 Module 的 User
仍可能保有 capability，直到 token 到期。

這是目前個人專案規模刻意接受的權衡。刪除 Module 是低頻維運操作，不是 runtime
kill switch，且不會自行關閉 guarded API routes。若須立即中止，必須另行從 service
或 deployment 移除 route，或人工撤銷受影響 sessions。未來若增加多位管理者、將
Module 刪除用於 incident response，或需要 compliance-grade 的立即撤權，必須改採
global Module epoch 或獨立 runtime availability check。

## Considered Options

- **Query the database on every request**: simplest, but every endpoint must join the User table, which adds cross-feature coupling and poor performance.
- **JWT plus Redis permission epoch (chosen)**: validates Modules without a database query on most requests and guarantees immediate revocation through epoch comparison.
- **Cache User permissions in Redis**: avoids the database but still requires cache-consistency management and is no simpler than storing the values in the JWT.
- **`permission_reauth` boolean flag (retired)**: refresh cleared the flag and incorrectly made an old access token valid again (H-02).
- **Use only an epoch and remove the JTI blacklist (rejected)**: logout could not immediately invalidate one access token without bumping the epoch and signing out every device.
