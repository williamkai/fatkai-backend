# PWA Offline Sync: Full-Module Rollout

## Status

Accepted. Documents the sync surface actually shipped in `v0.16.0` (commit `b135c92`, building on the idempotent-create work in `980bbe8`), which is substantially broader than the v0 pilot scoped in [ADR-0006](0006-pwa-offline-sync-pilot-body-metric.md). ADR-0006 remains as the historical record of why BodyMetricLog was chosen as the pilot; this ADR is the current source of truth for sync scope and must be kept in sync with `known-design-decisions.md` §17.

## What Changed Since ADR-0006

ADR-0006 scoped v0 as push-only, BodyMetricLog-only, and explicitly excluded Finance. None of those three constraints hold anymore:

- **Pull sync shipped**, not just push. Every synced table now exposes a `GET .../sync` cursor endpoint (`updated_at`-based, includes soft-deleted rows so a device can pick up tombstones).
- **Push idempotent create-or-return shipped far beyond BodyMetricLog.**
- **Finance is in scope**, not deferred.

## Current Sync Surface

### Pull cursor sync (`GET .../sync`, owner/creator-scoped, paginated by `since`)

| Feature | Endpoint file |
|---|---|
| Finance | `finance/accounts.py`, `finance/budgets.py`, `finance/categories.py`, `finance/goals.py`, `finance/transactions.py` |
| Fitness | `fitness/exercise.py`, `fitness/workout.py` |
| Nutrition | `nutrition/food_item.py`, `nutrition/diet_log.py` |
| Health | `health/body_metric.py` |

**Sync page size is a documented contract.** The five Finance `/sync` endpoints (`accounts`, `budgets`, `categories`, `goals`, `transactions`) use `per_page` default 100, maximum 200, instead of the general list default 20 and maximum 100 in AGENTS.md. A pull sync must drain the whole change set in few round trips, so the larger page is intentional; do not re-report it as a pagination violation. The other `*SyncParams` schemas (Health `BodyMetricSyncParams`, Fitness `ExerciseSyncParams` and `WorkoutSyncParams`, Nutrition `FoodSyncParams` and `DietLogSyncParams`, Life Calculator `LifeGoalSyncParams` and `LifeCalculatorPersonSyncParams`) use the same `per_page` default 100 and maximum 200; their non-sync list params keep the general default 20 and maximum 100.

Backed by the shared `BaseRepository._list_changed_since()` (`app/shared/base_repository.py`), reused by each feature's own `list_changed_since()` repository method. FoodItem/Exercise scope pull results to `is_public OR creator_id == user_id`; all other tables scope to `user_id == `.

### Push idempotent create-or-return (`client_uuid`-keyed, owner-scoped lookup before insert, re-checked on `IntegrityError`)

Implemented: `BodyMetricLog`, `DietLog`, `WorkoutSession`, `FoodItem`, `Exercise`, and all five Finance tables (`FinanceAccount`, `FinanceBudgetItem`, `FinanceCategory`, `FinanceGoal`, `FinanceTransaction`).

**Not implemented: `Note`.** `Note` carries `SyncUUIDMixin`/`client_uuid` on its create schema, but `NoteService.create_note` does not look it up before insert — a resend still hits the DB directly rather than returning the existing resource. This is the one remaining gap called out in known-design-decisions.md §17.

## Non-Goals (Still Deferred)

- No automatic conflict merge; a same-day/duplicate conflict still surfaces to the user (409) for manual resolution, unchanged from ADR-0006.
- `Note` push idempotency, per above.
- No native Android client (unchanged from ADR-0006).

## Cross-References

- `known-design-decisions.md` §17 tracks the same `client_uuid` idempotency gap list and must be updated alongside this ADR if the `Note` gap is closed.
- `app/api/v1/endpoints/sync_status.py` aggregates sync checkpoints across the tables above for the PWA's single "am I caught up" check.
