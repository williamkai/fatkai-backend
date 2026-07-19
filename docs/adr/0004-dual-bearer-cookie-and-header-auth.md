# Use HttpOnly Cookie Authentication for the Web Client

FATKAI has one supported client family: the Web application and its future PWA.
Authentication tokens are stored only in HttpOnly Cookies. `AccessTokenCookie`
reads the `access_token` Cookie for every protected request; it never accepts an
`Authorization` header. When only the `refresh_token` Cookie remains, the guard
returns a refresh-required error.

Login, Google OAuth callback, and refresh set the access and refresh Cookies and
return only session metadata. The JSON request and response contracts never carry
JWTs. Logout reads both Cookies, blacklists their JTIs, and clears both Cookies
only after revocation succeeds.

The former Android header transport and Android Google Sign-In endpoint were
removed. If a native client is introduced again, it must receive a separately
designed authentication contract rather than restoring token JSON to the Web API.

## Consequences

- The frontend uses `credentials: "include"`; it does not store JWTs or send an
  `Authorization` header.
- HttpOnly Cookies prevent in-page script from extracting a refresh token. XSS can
  still act as the current session, so CSP and input/output safety remain necessary.
- `SameSite=Lax` is appropriate while the frontend and API are same-site. A future
  cross-site deployment requires `SameSite=None; Secure` and an explicit CSRF
  design before changing the Cookie settings.
