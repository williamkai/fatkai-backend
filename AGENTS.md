# fatkai-api Agent Rules

Single source of truth for AI coding agents working in this repository. Keep agent-facing rules, skills, playbooks, and template instructions in English to reduce tokens. Use Traditional Chinese for user-facing output and required Chinese strings.

## Critical Rules

- **Domain language**: before changing code, read `CONTEXT.md` and relevant ADRs in `docs/adr/`. Use canonical terms exactly; do not invent synonyms.
- **Language boundary**: always respond and write code comments in Traditional Chinese (繁體中文). User-facing reports, including the entire `docs/code-review/current.md`, must also use Traditional Chinese. Preserve code identifiers, paths, commands, finding IDs, lens codes, enum values, canonical Domain terms, and third-party product names as written.
- **Minimal edits**: change only task-relevant code. Never rewrite an entire file for a local change.
- **Errors**: never swallow errors or return `None` to signal failure. Raise a typed `AppExceptionError`.
- **Schema warning**: after modifying any Pydantic schema, end the response with exactly: "**⚠️ 警告：Schema 已異動，請確認前端 types 與解析邏輯！**"
- **Code quality**: functions at most 50 lines; nested `if` at most 3 levels; every parameter and return value has a strict type hint.

## Agent Tool Adapters

| Tool | Entry point | Rule |
|---|---|---|
| Codex and other `AGENTS.md` agents | `AGENTS.md`, `.agents/skills/` | Read this file directly; load project skills on demand. |
| Claude Code | `CLAUDE.md`, `.claude/commands/` | Imports this file; commands only activate shared workflows. |
| GitHub Copilot | `.github/copilot-instructions.md`, `.agents/skills/` | Keep only pointers and Copilot-specific scope outside shared skills. |

Never duplicate shared rules in an adapter. Update this file or the canonical playbook once.

## Agent skills

### Issue tracker

Issues and PRDs are tracked in GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

Triage uses the canonical default label vocabulary. See `docs/agents/triage-labels.md`.

### Domain docs

This is a single-context repository with root `CONTEXT.md` and `docs/adr/`. See `docs/agents/domain.md`.

## Reference Index

| Topic | Source |
|---|---|
| Domain language | `CONTEXT.md` |
| Architecture decisions | `docs/adr/` |
| Integration test architecture | `docs/testing/integration-test-architecture.md` |
| Intentional implementation tradeoffs | `docs/decisions/known-design-decisions.md` |
| Production backup and restore | `docs/operations/backup-and-restore.md` |
| Migration failure recovery | `docs/operations/migration-failure-recovery.md` |
| Home server hardware | `docs/operations/server-hardware.md` |
| Image Toon worker Redis ACL checklist | `docs/operations/image-toon-redis-acl.md` |
| Image transform engine roadmap | `docs/planning/image-transform-engine.md` |
| Shop and ECPay payment plan | `docs/planning/shop.md` |
| Integrations layer migration status | `docs/planning/integrations-migration.md` |
| Unresolved review work | `docs/code-review/current.md` |
| Commit messages | `docs/agent-playbooks/commit-message.md` |
| Release SOP | `docs/agent-playbooks/release.md` |
| Code review | `docs/agent-playbooks/review-process.md` |
| Deep code review skill | `.agents/skills/deep-code-review/SKILL.md` |
| Task modes | `docs/agent-playbooks/task-modes.md` |
| Multi-agent orchestration via Herdr | `.agents/skills/herdr-orchestrator/SKILL.md` |
| Copilot review scope | `.github/copilot-instructions.md` |

Documentation authority:

1. Required: `CONTEXT.md`, this file, relevant ADRs, source code, and tests.
2. Reference: known-design decisions and active review findings.
3. Never read or edit `docs/my_note.md`; it is a personal note.

ADRs explain architecture choices; known-design records implementation details that should not be re-fixed as bugs. Feature behavior is authoritative in `app/features/<name>/`, `app/use_cases/`, and `app/api/v1/docs/`. Every review finding must cite a `file:line` actually read.

## Environment

- Package manager: `uv`. Check `pyproject.toml` before using a third-party package.
- Before adding a dependency, ask the user to run `uv add <pkg>` and wait for approval.
- Run tests only through Makefile `make test*` targets. Never run `pytest`, `uv run pytest`, or manually source `.env.test`.
- Infrastructure: PostgreSQL via asyncpg and SQLAlchemy async, Redis, Resend, Cloudflare Turnstile, and Sentry.
- Redis is active for token blacklisting, permission epochs, rate limiting, OAuth / email verification state, and OTPs.

## Architecture

The project uses Feature-Oriented Architecture:

```text
HTTP Request
  -> Endpoint
    -> Service             # one-feature business logic
    -> Use Case            # multi-step or cross-feature coordination
      -> Repository        # SQL access; flush only
        -> Model
  <- ResponseSchema[T]
```

```text
app/
├── api/v1/endpoints/      # parse input, call Service / Use Case, wrap response
├── api/v1/docs/           # OpenAPI copy
├── api/dependencies/      # providers/ assembly and guards/ interception
├── features/<feature>/    # models, repositories, schemas, services, optional use_cases
├── features/file/         # Infrastructure Feature
├── integrations/<vendor>/ # third-party wire formats: sign, send, parse, verify
├── use_cases/<domain>/    # cross-feature coordination and aggregate DTOs
├── shared/                # pure utilities only
├── core/                  # config, exceptions, bootstrap, factory
├── database/              # session, ORM base, Redis
└── models/__init__.py     # imports all ORM models for Alembic
```

### Feature Boundaries

| Layer | Cross-feature rule |
|---|---|
| Models | Foreign keys are allowed; use `TYPE_CHECKING` for type-only imports. |
| Repositories | Avoid cross-feature references unless a JOIN is unavoidable. |
| Services | Horizontal dependencies between business features are forbidden. |
| Service to `file/` | Allowed; `file` is the only injectable Infrastructure Feature. |
| Service / Use Case / guard to `integrations/` | Allowed by injection; see Integrations below. |
| Coordination | Use `features/<name>/use_cases/` within one feature and root `use_cases/` across features. |

- `user` is the Shared Kernel because its entity is referenced by foreign keys.
- `auth` may directly depend on `user`; no other feature may import User models or repositories at runtime. Type-only references may use `TYPE_CHECKING`.
- `shared/` contains no business logic. Before moving reused logic there, decide whether it belongs in a Use Case or should remain duplicated.
- A feature-only calculation helper may use either `feature/utils.py` or `feature/utils/`; another feature must not import it.

### Integrations

`app/integrations/<vendor>/` holds every call to a third-party service; follow ADR-0017.

- An integration only translates: build and sign requests or forms, send, parse the response, verify an inbound notification, and convert vendor or transport failures into a typed `AppExceptionError`.
- No business rules, no PostgreSQL or Redis, no import of `app.features`, `app.use_cases`, `app.database` or `app.api`. State a vendor flow needs between requests stays in the owning feature's Service.
- Callers: Service and Use Case by constructor injection; a guard for a pre-business check such as CAPTCHA. Endpoints and Repositories never use an integration.
- Assemble clients in `app/api/dependencies/providers/integrations.py`. A Service never constructs a client itself; tests replace it with `AsyncMock(spec=...)`.
- One directory per vendor, not per purpose. Vendor-specific field schemas live in that directory.
- Share timeout, logging and error conversion through `app/integrations/_http.py` by composition. No common base class, and the helper never retries.
- Configuration: a value that differs per environment or is a secret comes from `settings`; a value fixed by the vendor's protocol (endpoint URL, scope) is a module constant in that integration.
- New vendor code goes here from the start. Never call `httpx`, a vendor SDK, or a vendor URL from a feature. Existing code not yet moved is listed in `docs/planning/integrations-migration.md`.

### Schema Placement and Imports

| Schema | Location |
|---|---|
| Single-feature CRUD DTO or query params | `features/<name>/schemas/` |
| Cross-feature aggregate output | `use_cases/<domain>/schemas.py` |

- A Use Case may import feature CRUD DTOs internally, but its aggregate result type belongs in the Use Case layer.
- Feature `schemas/__init__.py` may contain only a module docstring. Unified `__all__` re-exports are forbidden.
- Consumers import the concrete module: `from app.features.<name>.schemas.<file>_schema import X`.
- `app/use_cases/__init__.py` may export Use Case classes, never schemas.
- Schema classes inherit only `AutoSchema`. Use field-level `Annotated` aliases for single-field rounding or sanitization and `model_validator` for cross-field invariants or PATCH reshaping.
- A PATCH field that may be omitted but rejects explicit `null` keeps the `X | None` type and adds `json_schema_extra=omit_null_in_json_schema` so OpenAPI does not advertise `null`; `tests/schemas/test_non_nullable_patch_fields_json_schema.py` enforces this.

Annotated alias placement:

| Scope | Location |
|---|---|
| Two or more features | `app/shared/numeric.py` or `app/shared/types.py` |
| Two or more schema files in one feature | private `schemas/_types.py` or `_decimal_types.py` |
| One schema file, fewer than 3 short aliases | top of that schema module |

Extract on the second consumer. `app/shared/numeric.py` owns generic Decimal helpers and `ApiDecimal`, not feature-specific precision aliases.

## Transaction and Layer Rules

One write API request has at most one final `commit()`:

| Path | Commit owner |
|---|---|
| Endpoint to one public Service write | Service commits once at the end. |
| Read or aggregate-only path | No explicit commit required. |
| Multi-step write Use Case | Use Case commits once after all preflight and flush work. |
| Repository | Never commits; flush only. |
| `get_db()` finalizer | Safety net only; no-op after an explicit commit. |

- A Use Case must not call multiple public Service write methods that each commit.
- Multi-step writes perform all validation and pre-write checks before the first write.
- Service / Use Case exceptions propagate so `get_db()` can roll back.

### Models

- Use SQLAlchemy 2.0 typed `Mapped` declarations.
- Foreign keys and heavily filtered fields use `index=True`.
- Prefer soft deletion with `deleted_at = now_utc()`.
- Every relationship uses `lazy="raise"`; repositories load the required graph explicitly.
- Cross-feature model type references use a `TYPE_CHECKING` guard.

### Repositories

- Inherit `BaseRepository[Model]`; repositories own SQL access only.
- Build `conditions = [...]` and pass `stmt.where(*conditions)`.
- Owner-scope every resource query; never fetch a User-owned row by id alone.
- List APIs paginate; default 20 and maximum 100 unless a documented API contract differs.
- Call `flush()`, never `commit()`.

### Services

- A Service owns business logic for one feature and injects only same-feature repositories.
- The only cross-feature Service dependencies allowed are `FileService` and integration clients from `app/integrations/`.
- A public write method validates, delegates to an uncommitted path where composition is needed, commits once, and returns a DTO.
- A private `_..._uncommitted` method contains the same business rules, flushes without committing, and returns an ORM object for Use Case composition.
- Never duplicate business rules in a Use Case merely to bypass a Service commit.

Class method order:

1. `__init__`
2. public methods
3. private `_` methods at the bottom

Classes with at most two methods may omit visual sectioning. Private static and class methods still belong at the bottom.

### Use Cases

- `features/<name>/use_cases/`: complex or multi-step orchestration inside one feature. A Service must not inject another business Service.
- `app/use_cases/`: coordination across multiple features.
- A write Use Case injects `AsyncSession`, completes preflight, calls `_..._uncommitted` Service methods, and commits exactly once.
- A read Use Case may coordinate repositories and delegate to Services without committing.

### Dependency Injection

```text
app/api/dependencies/
├── __init__.py     # unified public re-export for endpoint imports
├── providers/      # core, repositories, services, use cases, integrations
└── guards/         # auth, permissions, rate limits
```

- Providers never import guards; guards may import providers.
- Repository dependencies use the typed `get_repo(RepoClass)` factory.
- Wire Service and Use Case constructors in their provider modules.
- Endpoints import dependencies from `app.api.dependencies`, not provider internals.

## Numeric Precision

- Business writes, calculations, and aggregation use one Decimal path: `decimal_round(to_decimal(value), places)`.
- `round_float`, `float_to_decimal`, and `float(x)` normalization are forbidden in business paths.
- `AutoSchema` may serialize Decimal to JSON numbers; this is a transport concern.
- Display-only percentages may convert to float at final output, but sums and accounting remain Decimal.

Numeric constant placement:

- One self-evident use of 0, 1, 2, or 3: inline it and document the matching database column when needed.
- Two or more uses of one precision in a file: module-level `_FOO_PLACES`.
- Generic cross-feature rounding: `app/shared/numeric.py`.
- Shared by a second file in one feature: `features/<name>/constants.py`.

## Date and Time

Use only `app/utils/date_utils.py` entry points:

| Meaning | Helper |
|---|---|
| Instant: timestamptz writes, JWT expiry, soft-delete time | `now_utc()` |
| Calendar: record date, target date, today, age | `today_tpe()` |
| Instant converted to Taipei calendar date | `to_tpe_calendar_date(dt)` |
| Taipei month boundaries | `now_tpe()` |
| User-selected date range | `datetime.combine(d, time.min, tzinfo=TPE_TZ)` |
| SQL GROUP BY calendar date | `timestamptz_to_tpe_calendar_date()` |

`datetime.now(UTC)`, `datetime.now(UTC).date()`, and `date.today()` are forbidden in business code.

## Constants and Enums

Decision order:

1. Persisted enum: `app/shared/constants.py`.
2. Shared by two or more features: `app/shared/constants.py`.
3. API-only enum or Literal: owning feature or Use Case schema.
4. Private Use Case magic number: `use_cases/<name>/constants.py`.

- Never use magic strings in business logic.
- Consider a `constants/` package only after one file exceeds 400 lines; preserve `from app.shared.constants import X` compatibility.

## Endpoint and OpenAPI Rules

- Endpoints parse validated Pydantic input, apply dependencies, call one Service / Use Case, and wrap `ResponseSchema[T]`.
- Every endpoint injects `CurrentUser` by default; public means it does not inject `CurrentUser`.
- /admin/ routes secure access via CurrentSuperUser (either via router-level dependencies or handler parameter injection).
- OpenAPI summary, description, and response dictionaries live in `app/api/v1/docs/`, not inline.
- The docs directory mirrors endpoint domains. Domain `__init__.py` marks purpose only and does not aggregate constants.
- Import docs directly by matching module, for example `from app.api.v1.docs.finance import accounts as finance_doc`.
- Split a docs module after roughly 200 lines or when it covers multiple sub-routers; shared `BASE_RESPONSES` belongs in `_shared.py`.

Endpoint comments use three semantic levels only:

| Level | When | Format |
|---|---|---|
| Router | Multiple routers, mixed public routes, or special whole-file structure | 75-character three-line boundary |
| Router | One guarded `APIRouter` | Omit; the router already states the guard |
| Whole-file public router | Example: `note_public` | One line: `# Whole file Public; mounted at /v1/...` |
| Group | Two or more semantic groups in one file | `# --- group name ---` |
| Single line | Public, Turnstile, Cookie, or non-obvious behavior | One explanatory line |
| Standard CRUD endpoint | Always | No three-line box; separate handlers with a blank line |

- Do not duplicate OpenAPI summary or description in comments.
- Do not use untitled separators, `====` boxes, route numbering, or per-CRUD boxes.
- A handler body never repeats a public marker already shown above it.
- Bottom-of-file private functions use the fixed boundary and retain docstrings for IDE hover.
- Remove a top module docstring when it duplicates the Router-level comment.
- Fixed boundary: `# ─────────────────────────────────────────────────────────────────────────────`

## Security and Validation

### Input

- Every API input uses a Pydantic schema; never call `request.json()` directly.
- Strings define `min_length` and `max_length`; emails use `EmailStr`.
- Uploads enforce MIME types and `MAX_FILE_SIZE`.

### Authentication and Authorization

- Use `AccessTokenCookie`: Cookie-only, reads the `access_token` HttpOnly Cookie. Never accept an `Authorization` header or switch to `HTTPBearer`; see ADR-0004.
- Module access comes from the token's `active_modules` claim and permission epoch; follow ADR-0001.
- IDOR rule: never read or mutate a User-owned resource by id alone. Query with owner scope or verify `resource.user_id == current_user.user_id`; otherwise raise `AccessDeniedError`.

### Database and Secrets

- No raw SQL strings or f-string query construction.
- Hash passwords in request paths with `await security.hash_password_async()`; reserve `security.hash_password()` for non-request paths such as bootstrap and tests.
- Secrets come from `settings` and environment files; never hardcode them.
- Never log passwords, JWTs, or PII. Log `user_id`.
- Inside `except`, follow B904 and use `raise X from e` where wrapping an exception.

## Performance and Concurrency

- Never query in a loop. Use explicit joined-load for to-one and select-in-load for to-many relationships.
- All list APIs paginate unless their documented contract explicitly returns a bounded static set.
- Do not run concurrent queries through repositories sharing one `AsyncSession`; use sequential `await`.
- `asyncio.gather()` is allowed only for independent operations that do not share a session, such as external HTTP or separate connections.
- Offload non-critical email or statistics side effects to `BackgroundTasks`.

## SQLAlchemy Async Loader Rules

Every relationship uses `lazy="raise"`, so repositories decide the exact graph.

General rules:

- A loader is a function called at query time, such as `options(*self._read_opts())`.
- Loader helpers return `LoaderOptions` from `app.shared.types`, never a bare `tuple`.
- Never pre-build module-level tuples such as `_OPTS = (noload(User.role), ...)`; this can trigger mapper configuration during import.
- Repository loaders never change the repository rule of flush only, no commit.

Placement by scope:

| Scope | Placement and naming |
|---|---|
| Used by one repository | Private `@staticmethod _xxx_opts()` at the bottom of that repository class |
| Shared by repositories in one feature | Feature `repositories/_loaders.py`, public module name such as `user_scalar_opts()` |
| Similar need in another feature | Define a separate private loader in that repository |
| Genuinely shared inside one feature | That feature's `_loaders.py`, with explicit justification |

- A repository must never import another repository's loader.
- Cross-feature repositories must not import a feature's internal loader. Define the graph required by their own query.
- Duplication is preferable to coupling two query contracts that merely match today.
- Loader names describe what loads, not the caller: `_full_opts`, `_profile_only_opts`, `_module_access_opts`, `_scalar_opts`.
- `joinedload`: to-one; `selectinload`: to-many; `noload`: explicitly absent; `contains_eager`: a hand-written JOIN populates the relationship.

Before changing a loader, ask whether it describes a stable shared business need or only coincidentally matches another graph.

## Testing

### Running Tests

Use only these Makefile targets:

| Purpose | Command |
|---|---|
| All tests | `make test` |
| Service unit tests | `make test-services` |
| All integration tests | `make test-integration` |
| API integration tests | `make test-api` |
| Transactional Note pilot | `make test-note-pilot` |
| One file or node id | `make test-only f=tests/path/to/test_file.py` |
| Coverage | `make test-cov` |

Never run raw pytest, `python -m pytest`, `uv run pytest`, manual `MODE=testing`, or manual `source .env.test`. `test-only` accepts one file or node id; use the portfolio targets for directories.

### Test Tiers

| Tier | Directory | Database |
|---|---|---|
| Unit | `tests/services/`, `tests/core/` | No; use `AsyncMock(spec=...)` |
| Integration | `tests/integration/service/` | Real test database; shared harness also owns test Redis lifecycle |
| Infrastructure integration | `tests/integration/test_*.py` | Real resources declared by markers |
| API E2E | `tests/integration/api/` | Real test database/Redis and HTTPX `AsyncClient` |

- `conftest.py` validates testing mode and dedicated loopback test resources, holds a PostgreSQL advisory lock, migrates a clean schema to Alembic head once, and opens one outer transaction per integration test.
- Application requests and factories may commit their savepoints; the outer transaction rolls the case back. Test bodies never call `session.commit()` directly. The exception for real two-connection concurrency tests is documented in `docs/testing/integration-test-architecture.md`.
- Mark integration DB tests `transactional`; `Base.metadata.create_all()` and sync `TestClient` are forbidden.
- `make typecheck` covers `app` and the complete `tests` tree; do not maintain a separate migrated-file manifest.
- `make typecheck-workers` covers `workers/` with the `image-toon` dependency group installed (first run downloads CPU torch); tests under `tests/workers/` that need real Pillow skip themselves in the default environment.
- API integration tests use one real app lifespan and HTTPX `AsyncClient`; do not create an event loop or app per test.
- The current shared integration harness starts the app lifespan and cleans dedicated Redis for every integration case; mark Service and infrastructure tests `redis` even when their assertions only target PostgreSQL.
- Create ORM model instances only through `tests/utility/factory.py`; override relevant fields and use factory defaults.
- No shared state between tests and no bare `AsyncMock()` without `spec=`.
- Name tests `test_<scenario>_given_<condition>_will_<expected_result>`.
- Apply appropriate pytest markers such as `@pytest.mark.unit`.

When the user requests tests through `/test`, follow `docs/agent-playbooks/task-modes.md`: propose tier and coverage first, wait for approval, then generate functions of at most 50 lines and verify through Make.

## Branches, PRs and CI

- Daily work: this is a solo project; commit directly on `dev` and push. Do not create a feature branch or open a PR into `dev` unless the user asks. Run `make test` and `make typecheck` locally before pushing.
- Release gate: open a PR from `dev` into `main`; merge only on green CI. `.github/workflows/ci.yml` runs only on PRs into `main` and on pushes to `main` (not on `dev` pushes, to save private-repo Actions minutes): `ruff check`, `ruff format --check`, `make typecheck`, `make test` against PostgreSQL 18 + Redis service containers.
- Merging a PR never deploys. Production deploys only when a `vX.Y.Z` tag is pushed, or when `deploy.yml` is run manually (`workflow_dispatch`) with a valid `vX.Y.Z` tag selected; any other ref is rejected. Follow the release steps in `docs/agent-playbooks/release.md`; `deploy.yml` re-runs the same CI gate before building anything.
- Tags are created on a release commit during a release, never on a PR (a PR can only carry labels).
- CI runs the same commands as the Testing section; run them locally before pushing. Never skip, disable, or weaken a test to turn CI green. `make typecheck-workers` is not part of CI; run it locally when `workers/` or its dependencies change.

## Task Playbooks

Load playbooks only when relevant:

- Named task modes: `docs/agent-playbooks/task-modes.md`
- Commit-message requests: `docs/agent-playbooks/commit-message.md`
- Releases (version bump, tag, deploy): `docs/agent-playbooks/release.md`
- Code reviews and audits: `docs/agent-playbooks/review-process.md`

Natural-language requests apply the same playbook behavior.
