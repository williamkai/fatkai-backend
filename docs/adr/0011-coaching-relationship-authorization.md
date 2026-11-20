# Coaching Relationships Authorize Through the Relationship Row; Trainees Check Coach Eligibility Only During Invitation Preview and Acceptance

A Coach and a Trainee are two Users joined by a `CoachingRelationship` row, not by Roles. Each request is authorized in three steps: the requester's Module (from the JWT and permission epoch, per [ADR-0001](0001-module-access-in-jwt-with-redis-reauth.md) and [ADR-0010](0010-global-module-kill-switch-in-redis.md)), then the requester's participation and direction in an active relationship, then the owner-scoped data the relationship names. A client-supplied user id never grants access.

## Decision

- **Requester side uses the JWT only.** Coach-side operations (issue an invitation, and later write programs or read Trainee logs) are guarded by `require_module(FITNESS_COACHING)`. No database lookup is added for them.
- **Trainees query the Coach's Module only when previewing or accepting an invitation.** The Trainee's token says nothing about the Coach, so `AcceptInvitationUseCase` (and the preview) reads the Coach's current account state and `FITNESS_COACHING` status from the database once. Every other Trainee-side operation does not check the Coach's Module: a Module revocation pauses the Coach side only, existing programs stay usable, and the Trainee may end the relationship at any time. Program content is not sensitive; the sensitive direction (Coach reading Trainee data) is still blocked by the Coach's own guard.
- **Coach reads of Trainee data check the Trainee's side once per request.** `GET /coaching/relationships/{id}/workout-logs[...]` is guarded by the Coach's `FITNESS_COACHING` and `WORKOUT_LOG` (JWT). It then requires an active relationship where the requester is the Coach, and reads the Trainee's `users.is_active` and `WORKOUT_LOG` status from the database (one query). A Trainee who is deactivated or has lost `WORKOUT_LOG` answers 403, so a Module the Trainee can no longer use does not keep sharing its data. The Trainee id comes only from the relationship row; a missing, non-Coach, or ended relationship answers 404.
- **Training content (templates, programs, overrides).** Coach-side writes need the Coach's `FITNESS_COACHING` and `EXERCISE_LIB` (JWT); reads and deletes need `FITNESS_COACHING`. Program writes and override creation lock the active relationship row (`FOR UPDATE`) first, the same lock `end` takes, so they cannot succeed after the relationship ends. Override update and delete lock only the override row (joined to an active, Coach-owned relationship): once a relationship ends nothing reads its overrides, so a write racing `end` is harmless and is not worth a second lock. Templates are owner-scoped to the Coach. Trainee-side `my-training` and `workout-draft` need only `WORKOUT_LOG`: they list the Trainee's active relationships and never read the Coach's account or Module, so a revoked Coach's existing programs keep working until the Trainee ends the relationship.
- **`permission_epoch` is never a proxy for Coach eligibility.** Any Module, Role, or status change bumps it, so a changed epoch cannot tell a revoked Coach Module from an unrelated change.
- **Revocation pauses; ending is permanent.** A Module revocation never writes to a relationship. Only an explicit end sets `ended_at` and `ended_by_user_id`, and re-binding needs a new invitation and consent.
- **Admin is not a data bypass.** `admin` skips Module checks, but reading a Trainee's data still needs an active relationship.
- **Pending invitations are capped.** A Coach can hold at most `INVITATION_MAX_PENDING` (20) pending invitations; creating more returns 409 until some are revoked, accepted, or expire. The count check is not serialized, so concurrent creates may overshoot slightly, which is accepted.
- **Maintenance (ADR-0010).** Issuing, previewing, and accepting invitations are blocked while `FITNESS_COACHING` is disabled. Viewing, ending relationships, and revoking invitations stay available.

## Product decisions carried over from the planning record

The planning document `fitness-coaching.md` was retired after batches 1-3 shipped; its still-relevant product decisions live here. Current contracts are authoritative in `app/features/coaching/`, `app/use_cases/coaching/` and OpenAPI.

- **One Module, no Trainee Module.** `FITNESS_COACHING` is the only Coach Module; approval equals eligibility, it is not in the default grant set, and Trainees need only login.
- **Many-to-many, directed.** No limit on relationships; the same pair may coach each other. Only an active directed pair is unique. "Unfollow" is the same as ending the relationship.
- **Invitations.** Single use, 7-day expiry, no named recipient; only the token hash is stored and the token is shown once at creation. A forwarded link binds to the first Trainee who consents.
- **Data sharing.** A Coach reads the Trainee's entire Workout Log history (including before binding), with `note` and `title` shared. Body Metric, DietLog and private Notes are never shared. The consent text must say so.
- **Training content.** Template library (Coach-owned, reusable) and per-relationship Program (Monday-Sunday, seven cells, copied from templates as snapshots with no live reference). At most one active Program per relationship. An Override is a Taipei calendar day (today or later) that replaces the whole day of the Program. Content lengths for notes are capped at 200 characters; no limit on the number of templates or programs.
- **Exercises.** Only Public Exercises may be referenced; the Trainee's own save forks them through the existing `fork_exercise`. Coach Private Exercises are unsupported.
- **Import is plan A.** The Trainee reads the day's content, prefills the editor, and saves a normal Workout Log. No source link or completion tracking is stored; importing is append-only and may mix several plans. Source tracking (plan B) is a future option that requires a composable uncommitted create path in `WorkoutService`.
- **Ending is final for content.** Ending a relationship invalidates its Program and Overrides; the Trainee's own Workout Logs stay.

## Consequences

- Accept has a small race with an administrator revoking the Coach Module. It is accepted (known-design §78): the new relationship gives the revoked Coach no capability, because every Coach-side operation is still guarded by the Coach's own JWT.
- User foreign keys on invitations and relationships use `ON DELETE CASCADE`: when either User is deleted the link has no remaining meaning, and each Trainee's own Workout Logs are unaffected.

## Considered Options

- **Query the Coach's Module on every Trainee request (rejected)**: adds a lookup to hot paths to protect non-sensitive content, and makes a Trainee's plan vanish when a Coach is revoked.
- **Redis set of active Coaches (rejected)**: a second copy of authorization state to keep in sync with the ADR-0001 pre-publish and repair flow, for one low-frequency check.
- **Skip the Coach check at accept (rejected)**: a revoked Coach's old link could still bind new Trainees for up to 7 days.
- **Compare `permission_epoch` (rejected)**: see above.
