# Support Cookie and Authorization Header Authentication

On each request, `OAuth2DualBearer` tries credentials in this order: 1) the `access_token` Cookie, 2) the `Authorization: Bearer` header, and 3) if only the `refresh_token` Cookie exists, return a refresh-required error. The Web client uses Cookies, while the Android application uses the header; the two modes do not conflict.

Cookie-first is used because the Web application is the primary client and an `HttpOnly` Cookie reduces token exposure to XSS. Android cannot use the Web Cookie flow, so it falls back to the header. If the product becomes mobile-only, the Cookie path can be removed; if it becomes Web-only, the header path can be removed.

## Consequences

- Protected endpoints require no changes because the dependency-injection layer handles both modes transparently.
- When a `refresh_token` Cookie exists without an `access_token` Cookie, treat it as an expired Web token rather than missing authentication and return a clear refresh instruction.
