# Shop Is Not Gated by a Module

## Decision

The Shop is the one business capability outside the Module model. Browsing Products and Product Categories is public (no `CurrentUser`). Checkout and reading one's own orders require only a logged-in User; there is no `SHOP` entry in `ModuleCode` and no `require_module` guard. Product, Product Category and order administration stay under `/admin/` with `CurrentSuperUser`.

Modules exist to stop abuse of shared data such as the food database. Placing an order writes only the buyer's own rows, and making a customer apply and wait for approval before paying contradicts the purpose of a shop.

Because the Shop has no Module, the global kill switch of ADR-0010 does not cover it. Its replacement is a Shop-specific **checkout pause** switched by an Admin:

- While paused, browsing still works and creating an order returns `503` for regular Users; an `admin` can still check out to verify a fix, mirroring ADR-0010.
- The pause never blocks the payment provider's inbound notification. A buyer already redirected to the provider may still be paying, and dropping that notification would leave a paid order unrecorded.

The checkout pause is **not implemented yet**. The Shop currently runs only against the payment provider's test environment, where a failure costs nothing. It is a hard precondition for accepting real money.

A separate deployment setting, `SHOP_ENABLED`, decides whether the Shop exists at all in an environment. While it is off, every Shop route, including the public ones and the inbound notification, returns `404`. Production keeps it off until the Shop sells for real, so a public shop page backed by the provider's test environment is never exposed to visitors. It is not the checkout pause: `SHOP_ENABLED` answers "does this capability exist here", the checkout pause answers "it exists but is not taking orders right now".

## Consequences

- `CONTEXT.md`'s premise that capabilities are enabled by Module now has one documented exception.
- Until the checkout pause exists, the only ways to stop checkout are unpublishing Products or redeploying. Acceptable for the test environment only.
- A single abusive buyer is handled by deactivating the account, not by revoking a Module.
- Adding the checkout pause later needs no data-model change.

## Considered Options

- **`SHOP` Module requiring application (rejected)**: blocks customers from paying until an Admin approves them.
- **`SHOP` Module granted automatically at registration (rejected)**: its only gain is reusing the ADR-0010 kill switch, at the cost of a grant row per User and a Module that is never really applied for. Per-User revocation has no realistic use that account deactivation does not already cover.
- **Environment variable switch (rejected)**: needs a restart to take effect and gives the Admin no way to verify a fix before reopening.
