# PWA Offline Sync Pilot: BodyMetricLog Push Contract

> **Status**: Historical pilot record, superseded by [ADR-0007](0007-pwa-offline-sync-full-module-rollout.md). The "Non-Goals for v0" section below (no pull sync, Finance excluded, other tables not idempotent) described the state as of this ADR's writing only and no longer reflects the shipped system — see ADR-0007 for the current sync scope. Kept as-is for history; do not use this document to reason about current behavior.

There is no planned native Android client (see known-design-decisions.md §17). The only offline client under design is a Vue PWA (`williamkai-vue-frontend`) with its own local database. Rather than designing a full sync protocol for every module up front, this ADR scopes a minimal, throwaway-if-wrong v0 contract for **one entity, BodyMetricLog**, to validate the pattern (local schema shape, permission gating, idempotent push) before replicating it to Workout/DietLog/Note/Exercise/FoodItem.

## Why BodyMetricLog Is the Pilot

- No Fork/snapshot relation (unlike Exercise, FoodItem, DietLog, WorkoutSet referencing Exercise) — a record is fully self-contained, so the PWA never has to solve "reference an existing catalog entity while offline."
- No file upload (unlike Note, whose attachments are derived server-side from `content` and inherently require connectivity).
- `BodyMetricCreate`'s own docstring already states the contract the pilot needs: *"前端只需傳入實測數據，BMR 與 TDEE 由後端 Service 自動計算"* — derived fields (`bmr`, `tdee`, `target_calories`) are server-only by existing design. The PWA never needs to replicate that formula locally; it only stores raw inputs offline.
- The `uq_body_metric_user_date` constraint (one record per user per calendar day) is a realistic, bounded conflict case to prove out the pattern without inventing hypothetical ones.

## Non-Goals for v0

- No pull/incremental sync (server → PWA). v0 is push-only: PWA → server.
- No automatic conflict merge. A same-day double-create from two offline devices surfaces as a conflict for the user to resolve manually (see below); it is not auto-resolved.
- No new sync-specific endpoint. v0 reuses the existing `POST /PATCH /DELETE /v1/body-metrics` routes as-is.
- Does not resolve the Exercise/FoodItem offline-fork problem. That is a separate, harder design question for the Workout/DietLog pilot phase and is intentionally deferred.
- Does not touch the Finance module (per the existing decision to handle Finance in its own round).

## Local PWA Schema (Additive to the Server Fields)

The PWA stores the same fields as `BodyMetricCreate` (`record_date`, `weight`, `height`, `body_fat`, `activity_level`, `client_uuid`), plus local-only bookkeeping the server has no concept of:

| Field | Purpose |
|---|---|
| `client_uuid` | Generated locally at creation time. Immutable. This is the record's identity until it has a server id. |
| `server_id` | `null` until the first successful push confirms it. Required afterward because `PATCH/DELETE /v1/body-metrics/{log_id}` is keyed by the integer id, not `client_uuid`. |
| `sync_status` | `pending_create` \| `pending_update` \| `pending_delete` \| `synced` \| `conflict`. Drives what the next push attempt does. |

An offline edit or delete on a record with no `server_id` yet just mutates or drops the local queued create — it never calls the API, because there is nothing on the server to target yet.

## Permission Gating Flow

No new permission system is needed; this reuses the existing module-access gate (ADR-0001). `POST/PATCH/DELETE /v1/body-metrics` are already behind `require_module(ModuleCode.BODY_METRIC)`.

- **Client-side toggle** ("啟用同步", local setting only): decides whether the PWA *attempts* a push at all. Off → pure local mode, no network calls.
- **Server-side authorization** (existing, unchanged): decides whether the attempt is allowed. A push while the toggle is on but the module isn't `active` returns `AccessDeniedError` (403).
- The PWA must treat a 403 from a sync call as **permission-blocked**, not a transient network failure: stop retrying, surface "需要先申請 BODY_METRIC 模組" to the user, and keep operating offline. Retrying a 403 in a loop is a bug, not resilience.

## v0 Push Contract (Reusing Existing Endpoints)

| Local state | Action on sync | Existing endpoint | Notes |
|---|---|---|---|
| `pending_create` | Create | `POST /v1/body-metrics` | Idempotent by `client_uuid` (see below) — safe to retry after an uncertain network failure. |
| `pending_update` | Update | `PATCH /v1/body-metrics/{server_id}` | 404 response means another device already deleted it; drop locally, do not resurrect. |
| `pending_delete` | Delete | `DELETE /v1/body-metrics/{server_id}` | 404 response is treated as success (already gone). |
| Server responds `ConflictError` (409, same-day duplicate) | — | — | Surface to the user as "此日期已有紀錄" for manual resolution. Do not auto-merge. |

### Backend gap: idempotent create by `client_uuid` — done

This was exactly the gap recorded in known-design-decisions.md §17. It is now closed for `BodyMetricLog` only (still open for the other `SyncUUIDMixin` tables — re-evaluate per module as their pilots start):

- `BodyMetricLogRepository.get_by_user_and_client_uuid(user_id, client_uuid)` — owner-scoped lookup.
- `BodyMetricService._create_log_uncommitted`: looks up by `(user_id, client_uuid)` before insert and returns the existing row as-is if found (idempotent create-or-return); on `IntegrityError`, re-checks by `client_uuid` first — if that finds a row, the race was a `client_uuid` collision and it returns that row; otherwise it is the pre-existing same-day-duplicate case and `ConflictError` is raised as before.

Covered by unit tests in `tests/services/test_body_metric_service.py` and the existing integration/API suites (no regressions).

## Sequencing After This Pilot

Once the above is implemented and the PWA has round-tripped create/update/delete for BodyMetricLog end-to-end (including the permission-blocked and same-day-conflict paths), replicate the same local-schema + gating + idempotent-create pattern to Note, then WorkoutSession/WorkoutSet and DietLog (which additionally require deciding the Exercise/FoodItem offline-fork question), then revisit Finance.
