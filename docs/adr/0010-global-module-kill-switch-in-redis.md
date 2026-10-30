# Global Module Kill Switch Uses a Redis Set Checked After JWT Module Validation

Supersedes known-design §8's "`SystemModule.is_active` is not a runtime kill switch" and ADR-0001's "SystemModule deletion exception". ADR-0001's JWT `active_modules` plus permission epoch model for per-User access still holds.

## Decision

`SystemModule.is_active=false` is a maintenance switch. While a Module is disabled, a regular User who holds it in `active_modules` receives `503 MODULE_UNAVAILABLE` from `require_module`; granting, revoking, or re-applying is not needed, and re-enabling restores access immediately. An `admin` still bypasses every Module check, so an administrator can verify a fix before reopening the Module. A User without the Module still gets `403` first, so the guard never reveals maintenance state to Users who could not use the Module anyway.

The database row is the only source of truth. Redis key `system_modules:disabled` (a set of Module codes) is a cache of the disabled rows:

- `require_module` reads the set once per guarded request, after the JWT claim check. A Redis failure fails closed with `503 SYS_REDIS_UNAVAILABLE`, like the permission epoch check.
- `UpdateSystemModuleUseCase` writes the set fail-closed: disabling adds the code **before** commit; enabling removes it only **after** commit. A Redis failure returns 503 and the admin retries the same PATCH, which always re-syncs.
- App startup rebuilds the whole set from the database in one transaction pipeline, so a Redis restart or flush cannot leave a disabled Module open after the next deploy or restart.

`DELETE /admin/modules/{id}` is removed. The Module catalog is fixed by `ModuleCode` and bootstrap recreated a deleted row on restart, while the FK cascade had already erased every User's grants for it; deleting was never a usable way to stop a Module.

## Consequences

- One extra Redis `SMEMBERS` per Module-guarded request for regular Users. The set holds at most a few codes.
- If Redis is flushed while the app keeps running, disabled Modules reopen until the next startup or the next PATCH of that Module.
- The PWA must not treat `MODULE_UNAVAILABLE` as "server unreachable": keep drafts pending for the disabled Module instead of switching every Module to offline mode.
- `SystemModule.is_active` no longer only hides the catalog and blocks new applications; it also blocks use. Exception: `CHAT` only gates room creation (see `CONTEXT.md`); disabling it does not block existing rooms (known-design §100).
- Exception by design: tokenless public paths are covered too where they have an owner. The `date_invite` Guest entry points check the Host's `is_active` and the `DATE_INVITE` availability (401 `AUTH_FAILED` / 503 `MODULE_UNAVAILABLE`) via a dedicated dependency, since they carry no JWT and therefore no `require_module`.

## Considered Options

- **Revoke every User's grant (rejected)**: re-enabling needs every grant re-issued, and maintenance state gets mixed into User authorization history.
- **Intersect with active Modules only at token issuance (rejected)**: existing access tokens keep the claim for up to 60 minutes, so it is not an immediate switch.
- **Global Module epoch that invalidates tokens (rejected)**: forces every User to refresh on each toggle and still needs a per-request lookup.
- **Store the enabled set instead of the disabled set (rejected)**: an empty or flushed Redis would disable every Module.
