# Fatkai API

FastAPI backend for personal health and finance management. Fatkai covers nutrition logs, body metrics, workouts, Notes, file uploads, and Finance while supporting both Web clients through HttpOnly Cookies and Android clients through JWT Bearer headers.

## Technology

| Category | Technology |
|---|---|
| Language | Python 3.14+ |
| Web framework | FastAPI |
| ORM and database | SQLAlchemy 2.0 async, PostgreSQL, asyncpg |
| Cache and ephemeral state | Redis |
| Validation | Pydantic v2 |
| Migrations | Alembic |
| Package manager | uv |
| Quality | Ruff, Pyright, pytest |
| Authentication | JWT HS256, Google OAuth2 PKCE, Android Google Sign-In |
| External services | Resend, Cloudflare Turnstile, Sentry |
| File storage | Local `UPLOAD_DIR`, replaceable behind the File feature |

## Architecture

The project uses Feature-Oriented Architecture and keeps HTTP, business logic, and persistence responsibilities separate:

```text
HTTP Request
  -> Endpoint
    -> Service              # one-feature business logic
    -> Use Case             # multi-step or cross-feature coordination
      -> Repository         # SQL access; flush only
        -> ORM Model
  <- ResponseSchema[T]
```

```text
app/
├── api/
│   ├── v1/endpoints/       # route parsing, dependencies, response wrapping
│   ├── v1/docs/            # OpenAPI summaries and response metadata
│   └── dependencies/       # providers and guards
├── features/
│   ├── auth/               # identity and authentication flows
│   ├── user/               # User, profile, Role, and Module access
│   ├── nutrition/          # FoodItems and DietLogs
│   ├── health/             # BodyMetrics and TDEE
│   ├── fitness/            # Exercises and Workout Logs
│   ├── note/               # Notes and attachments
│   ├── finance/            # Accounts, Categories, Budgets, Goals, Transactions
│   └── file/               # infrastructure feature for file management
├── use_cases/              # cross-feature coordination
├── shared/                 # pure utilities, constants, schemas, and types
├── core/                   # configuration, exceptions, bootstrap, app factory
├── database/               # PostgreSQL sessions, ORM base, Redis
└── models/                 # ORM import aggregation for Alembic
```

Key dependency rules:

- Business feature Services do not depend horizontally on another business feature Service.
- Cross-feature work belongs in `app/use_cases/`.
- Complex multi-step work within one feature belongs in `app/features/<name>/use_cases/`.
- Repositories flush but never commit.
- A public Service write commits once; a multi-step Use Case owns the single final commit.
- `file/` is the only Infrastructure Feature that any Service may inject directly.
- Model relationships use `lazy="raise"`; repositories choose explicit loaders.

The complete engineering rules and examples are in [`AGENTS.md`](AGENTS.md).

## Domain Capabilities

| Capability | Main concepts |
|---|---|
| Identity and access | User, Role, Module, permission epoch, token rotation |
| Nutrition | Public and Private FoodItems, Fork-on-Log, DietLog Snapshots |
| Health | BodyMetrics, BMR, TDEE, target calories |
| Fitness | Public and Private Exercises, Workout Sessions and Sets |
| Note | Private, profile, and public Notes with file attachments |
| Finance | Asset and Liability Accounts, child Accounts, Transactions, Categories, Budgets, linked Goals |
| Files | Upload lifecycle, Note attachments, orphan administration |

Canonical terminology is defined in [`CONTEXT.md`](CONTEXT.md). Architecture decisions live in [`docs/adr/`](docs/adr/), and implementation tradeoffs live in [`docs/decisions/known-design-decisions.md`](docs/decisions/known-design-decisions.md).

## Authentication

```text
Web:     HttpOnly access_token and refresh_token Cookies
Android: Authorization: Bearer <access_token>; refresh token in request body
```

- `OAuth2DualBearer` checks the access-token Cookie first, then the Bearer header.
- Access tokens contain Role, active Modules, and permission epoch so Module guards avoid a database query.
- Redis stores JTI revocation, permission epochs, OAuth state, email-verification state, and rate-limit state.
- Refresh reloads current User permissions before issuing new tokens.
- Web Google OAuth uses Authorization Code with PKCE.
- Android Google Sign-In verifies the Google ID token audience.
- Login, registration, and verification resend flows use Cloudflare Turnstile.

See [ADR-0001](docs/adr/0001-module-access-in-jwt-with-redis-reauth.md) and [ADR-0004](docs/adr/0004-dual-bearer-cookie-and-header-auth.md) for the authorization decisions.

## Quick Start

Prerequisites:

- [Docker](https://www.docker.com/)
- [uv](https://docs.astral.sh/uv/)
- Python 3.14+

Install dependencies and configure the environment:

```bash
uv sync
cp .env.example .env
```

At minimum, configure `SECRET_KEY`, `DATABASE__POSTGRES__*`, and `DATABASE__REDIS__*`. Google OAuth, Resend, and Sentry settings are optional for the corresponding integrations.

Start infrastructure, migrate, and run the development server:

```bash
make db-up
make mig-up
make run
```

- Swagger UI: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- Health endpoint: <http://localhost:8000/health>

## Development Commands

```bash
# Application
make run
make run-workers

# Quality
make lint
make format
make typecheck

# Tests; Makefile loads .env.test
make test
make test-services
make test-only f=tests/path/to/test_file.py
make test-cov

# Database migrations
make mig-gen m="add_new_table"
make mig-up
make mig-down
make mig-status

# Infrastructure
make db-up
make db-down
make db-clean
```

Tests must run through the `make test*` targets; do not invoke pytest directly. `make db-clean` removes database volumes.

## Documentation

| Purpose | Source |
|---|---|
| AI agent and engineering rules | [`AGENTS.md`](AGENTS.md) |
| Canonical domain language | [`CONTEXT.md`](CONTEXT.md) |
| Architecture decisions | [`docs/adr/`](docs/adr/) |
| Known implementation tradeoffs | [`known-design-decisions.md`](docs/decisions/known-design-decisions.md) |
| Production backup and restore | [`backup-and-restore.md`](docs/operations/backup-and-restore.md) |
| Active review continuation | [`docs/code-review/current.md`](docs/code-review/current.md) |
| OpenAPI contract text | `app/api/v1/docs/` and the running `/docs` UI |

Feature behavior is authoritative in `app/features/<name>/`, `app/use_cases/`, tests, and OpenAPI documentation. Keep this README as an overview rather than duplicating endpoint or table contracts.

## License

MIT
