# External Services Are Called Through an Integrations Layer

## Decision

Code that talks to a third-party service lives in `app/integrations/<vendor>/`, a layer beside `app/features/`. A feature is something this application owns; an integration is the wire format of something it does not own.

An integration only translates:

- It builds outbound requests or forms, signs them, sends them, parses the vendor's response, verifies a vendor's inbound notification, and converts vendor and transport failures into typed `AppExceptionError` subclasses.
- It holds no business rule. It does not know what an Order, a User or a verification email is; it receives plain values and returns plain values or its own schemas.
- It does not touch PostgreSQL or Redis and never imports `app.features`, `app.use_cases`, `app.database` or `app.api`. It may import `app.core` (settings, exceptions) and `app.shared`.

State that a vendor flow needs between two requests (an OAuth PKCE verifier, a store-map session) is business state and stays in the owning feature's Service.

Who may use it:

| Caller | Allowed |
|---|---|
| Service, Use Case | Yes, by constructor injection |
| Guard | Yes, for a pre-business check such as CAPTCHA verification |
| Endpoint, Repository | No |
| Another integration | No; share through `app/integrations/_http.py` only |

Integration clients are assembled in `app/api/dependencies/providers/integrations.py` and injected. A Service never constructs one itself, so a test replaces it with `AsyncMock(spec=...)` and no test reaches a real vendor.

Vendors are grouped by who they are, not by what they are used for: `ecpay/` holds both logistics and payment because they share one signature scheme and one merchant configuration.

Shared behaviour is composed, not inherited. `app/integrations/_http.py` provides one helper that applies a timeout, measures duration, logs vendor and operation in one format, and converts transport errors. Each client is an independent class that calls the helper; there is no common base class. The vendors differ too much for one: Turnstile is a plain HTTP POST, Google OAuth goes through `authlib`, Resend is a synchronous SDK, and the ECPay store map makes no outbound call at all.

The helper never retries. Repeating a payment or refund request can charge twice, so a caller that wants a retry writes it explicitly where the operation is known to be idempotent.

Exceptions stay in `app/core/exceptions/types.py` and secrets stay in `settings`, as for every other layer.

## Consequences

- `file` is no longer the only cross-feature dependency a Service may inject; integration clients are the second kind. `file` remains the only Infrastructure Feature, because it owns tables and business rules and integrations own neither.
- Turnstile, Google OAuth and Resend, written before this decision inside `features/auth/services/`, move here. Their business halves stay in `auth`: the Redis PKCE state, and the subject and body of each email.
- Browser push (`pywebpush`) and the ECPay store-map form, which also predate this decision, move to `webpush/` and `ecpay/`. Their business halves stay in `notification` (which subscriptions to delete) and `shop` (the store-map session). `docs/planning/integrations-migration.md` tracks what is left.
- Endpoints that called Turnstile, Google OAuth or the email sender directly stop doing so. CAPTCHA verification becomes a guard; the others go through an `auth` Service.
- Replacing a vendor changes one directory and one provider. Adding a second vendor for the same purpose needs a feature-side choice of client, not a change here.
- An integration cannot be tested through the database harness; it is unit-tested against recorded vendor payloads.

## Considered Options

- **Keep vendor calls inside the feature that uses them (rejected)**: works while one feature uses one simple vendor. ECPay is used by logistics and payment, must verify signed server-to-server notifications, and moves money; spreading that across Services makes it hard to test and hard to audit.
- **One Infrastructure Feature per vendor under `app/features/` (rejected)**: blurs which features may be injected across features, and gives a vendor wrapper the shape of a feature (models, repositories) that it will never fill.
- **Group by purpose (`payment/`, `logistics/`, `email/`) (rejected)**: splits one vendor's shared signature and configuration across directories, in exchange for a vendor-swap abstraction that no purpose needs today.
- **Common `BaseIntegration` class (rejected)**: the only shared behaviour is timeout, logging and error conversion. A base class owning an HTTP client would be unused by the SDK-based clients and would grow parameters to suit each vendor.
- **Let the integration finish the business flow, e.g. mark an Order paid (rejected)**: makes the layer depend on features, creating a two-way dependency and tying business rules to one vendor.
