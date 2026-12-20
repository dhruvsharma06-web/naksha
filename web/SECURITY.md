# Front-end security (S4.1)

What the web app does to limit damage from bad input and from injected content, and what is still open. The headers are set in `next.config.ts`; the input checks are in `lib/ui/safe.ts`. Everything here runs in the browser or in the Next.js server; none of it replaces the checks the API must do (section 7).

## 1. Response headers

Set for every route (HTML, `/_next/static/*`, `/sample/*`) by `securityHeaders()` in `next.config.ts`. `poweredByHeader` is off, so there is no `X-Powered-By`.

| Header | Value | Why |
|---|---|---|
| `Content-Security-Policy` | see below | Limits where scripts, images, frames and network calls may go. |
| `X-Content-Type-Options` | `nosniff` | The browser must not guess a file type, so an uploaded or served file is not run as script. |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | Other sites see only the origin, not the project path. |
| `X-Frame-Options` | `DENY` | No clickjacking by framing the app (older browsers; `frame-ancestors` covers the rest). |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()` | The app uses none of these browser features, so they are off. A file input that opens the phone camera is an OS picker and is not affected. |
| `Cross-Origin-Opener-Policy` | `same-origin` | Other windows cannot reach this one through `window.opener`. There is no COEP: it would block cross-origin S3 requests that lack CORP headers. |
| `Strict-Transport-Security` | `max-age=31536000` | Production builds only (not `next dev`). No `includeSubDomains` or `preload`, so other subdomains of the host domain are not pinned. Browsers ignore it over plain http, so localhost is not affected. |

Production CSP (no API URL set):

```
default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self' data:; connect-src 'self' https://*.amazonaws.com; worker-src 'self' blob:; object-src blob:; frame-src 'self' blob:; media-src 'self' blob:; manifest-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

- `object-src blob:` and `frame-src 'self' blob:` exist because `FilePick` previews a picked PDF in an `<object>` with a `blob:` URL that this app creates.
- `img-src` allows `blob:` for photo previews and `data:` for inline icons.
- In `next dev` only, `script-src` adds `'unsafe-eval'` (React's development tooling needs it) and `connect-src` adds `ws: wss:` (hot reload). A production build has neither. The unit test `test_buildCsp_production_exact` locks the string.
- There is no `upgrade-insecure-requests`, because local development and the end-to-end tests use `http://localhost`. HTTPS is enforced at the edge (section 7).

## 2. Why there is no nonce, and what `'unsafe-inline'` means here

A nonce-based CSP needs every page to be rendered per request. The Next.js guide (`node_modules/next/dist/docs/app/guides/content-security-policy.md`) says Partial Prerendering is incompatible with a nonce CSP, and this app uses `cacheComponents` and `partialPrefetching`. Next's App Router also writes inline `<script>` tags, so without a nonce `script-src` needs `'unsafe-inline'`.

That means the CSP does not stop an injected inline script by itself. The protection against injection is therefore elsewhere:

- React escapes all text it renders.
- No `dangerouslySetInnerHTML`, `innerHTML`, `eval` or `document.write` exists in the source. `lib/ui/source-audit.test.ts` fails if one is added.
- The one link built from data (the benchmark source on the quotes page) goes through `safeHttpUrl`.
- No third-party script origin is allowed. `connect-src`, `frame-ancestors`, `base-uri`, `form-action` and `object-src` are still restricted.
- The plan validator is precompiled (see section 4), so the page does not need `'unsafe-eval'`.

Not done: experimental Subresource Integrity (flagged experimental in the Next docs), and a `proxy.ts` nonce (would mean turning off `cacheComponents`).

## 3. `connect-src` origins

`'self'`, the API origin, and `https://*.amazonaws.com`.

- The API origin comes from `NEXT_PUBLIC_API_URL` **when `next build` runs** (the headers are baked into the routes manifest, like `NEXT_PUBLIC_*` inlining). Unset or empty (sample mode) and a value starting with `/` add nothing. An absolute http(s) URL adds its origin. Anything else makes the build fail with `NEXT_PUBLIC_API_URL must be an absolute http(s) URL or a path starting with '/'`, rather than ship a policy that blocks the API.
- `https://*.amazonaws.com` covers presigned S3 uploads (`https://<bucket>.s3.<region>.amazonaws.com/...` and the path style). This also allows connections to any `*.amazonaws.com` host, including buckets we do not own; CSP cannot narrow it further because a wildcard is only allowed in the leftmost label. Replace it with the exact bucket origin once the bucket name is fixed.
- To serve uploads from CloudFront or a custom domain, add that origin next to `UPLOAD_ORIGIN` in `next.config.ts` and add a case to `next.config.test.ts`. Do not widen to `https:` or `*`.

## 4. Input checks (`lib/ui/safe.ts`, pure and unit-tested)

| Input | Check | Where used |
|---|---|---|
| Photo or PDF pick | Declared type and size (`checkUpload`, `lib/ui/studio.ts`), then the first 12 bytes must match the declared type (`checkSignature`: JPEG, PNG, WebP, PDF). A renamed file is refused. | `FilePick`, hence the studio, the editor plan import and `SitePhotoUpload` |
| Import JSON | `checkJsonImport`: JSON type (or `.json` name with an empty or `text/plain` type), not empty, at most 2 MB. Then `JSON.parse`, then the schema check. | `EditorApp` |
| Plan schema | `lib/plan/validate.ts` runs a validator precompiled from `contracts/plan.schema.json` by `scripts/sync-contracts.mjs` (ajv standalone). Compiling the schema in the browser uses `new Function`, which the CSP forbids. | editor import |
| Links from data | `safeHttpUrl`: only absolute `http:` or `https:` URLs, no credentials, at most 2048 characters, else shown as plain text. | quotes page benchmark source |
| Error text | `userMessage`: control characters removed, whitespace collapsed, at most 300 characters. React still escapes it. | `ErrorBox`, `SitePhotoUpload`, `EditorApp` |
| Route parameters | Project ids go through `encodeURIComponent` in `lib/api/client.ts`, `ProjectTabs` and the `new` and `ChangeRequest` routers. The design version must be a whole number from 1. `SampleApi` accepts only the listed sample project ids. | all pages |
| Upload URL | `uploadToPresignedUrl` refuses a non-https URL and does not send the bearer token to S3. | `SitePhotoUpload` (live mode) |

The signature check is a first gate in the browser. A file can still be crafted with a valid header; the server must check again (section 7).

## 5. Storage

Only two things are kept in `localStorage`: the editor draft (`naksha.editor.v1`) and the budget numbers (`naksha.budget.v1.<project>`). Neither holds secrets. No `sessionStorage` or cookies are used. The bearer token is only produced by the `getToken` callback in `HttpApi`; it is not stored or logged. No component calls `console.*`.

## 6. Automated checks

- `lib/ui/source-audit.test.ts` (vitest) scans `app/`, `components/` and `lib/` and fails on `dangerouslySetInnerHTML`, `innerHTML =`, `document.write`, `console.*`, `eval` or `new Function`, `sessionStorage` or cookies, `localStorage.setItem` outside the editor and budget files, `href={...url}` built from data, and `target="_blank"` without `noopener`.
- `next.config.test.ts` and `lib/ui/safe.test.ts` (vitest) lock the header values and the helpers.
- `e2e/security.spec.ts` (Playwright, production build): headers on all ten pages and on a static script, rendering of 2D and 3D and all pages with no CSP violation (the CSP is never bypassed), blob previews of a photo and a PDF, https-only benchmark links, a `javascript:` source URL from data shown as text, a non-JSON import refused, and a renamed file refused.
- `e2e/a11y.spec.ts` covers accessibility.

## 7. Remaining, for the API and infrastructure side

These are outside `/web` and are not done here:

- Cognito sign-in and the token returned by `getToken`.
- API-side validation (CR-3, CR-4, CR-5, CR-15), ownership checks per project (CR-6), idempotent approval (CR-1), rate limits and a 429 reply (CR-8), webhook hardening (CR-7).
- S3 content-type and size enforcement and server-side magic-byte checks on uploads.
- HTTPS enforcement, HSTS at the edge and a WAF at Amplify or CloudFront.
- Adding any upload CDN origin to `connect-src` (section 3).
- `microphone=(self)` if the voice brief (C1) is built, and `geolocation=(self)` if Plot Scan needs it.
- Not run: a dev-server hot-reload check with the development CSP (the end-to-end tests use `next start`).
