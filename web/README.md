# Naksha web app

The browser side of Naksha: design a home with exact measurements, check it against building rules and Vastu, see it in 3D, and follow the cost and the build. Next.js 16 (App Router), TypeScript, Tailwind, react-three-fiber.

## Sample mode

Without `NEXT_PUBLIC_API_URL` the app runs in sample mode and needs no backend. Every page reads the repo fixtures and shows a **SAMPLE DATA** banner. `scripts/sync-contracts.mjs` copies `contracts/plan.schema.json` and `fixtures/*.json` into `lib/generated/` and `public/sample/` (both git-ignored) before `dev`, `build`, `test` and `typecheck`, and precompiles the plan validator. Anything the fixtures do not cover shows "no sample data" or "needs the live API"; nothing is invented. Set `NEXT_PUBLIC_API_URL` to the API address to use the live API (needs the API deployed; it is not part of this folder).

## Pages

| Route | What it shows | Needs the live API |
|---|---|---|
| `/` | Pitch, links to a new project and the editor, the two sample projects. | Project list |
| `/projects/new` | A brief form; "Generate design". | Creating the project and design run |
| `/projects/[id]/designs/[v]` | 2D plan, 3D house, walk mode, element details, rule and Vastu findings with citations, change request box. | Other projects, new versions, the glTF file |
| `/projects/[id]/boq` | Bill of quantities by construction stage. | Other projects |
| `/projects/[id]/quotes` | Quote check against the schedule of rates, counter-offer draft, budget by stage. | Reading a new quote, approving and sending |
| `/projects/[id]/value` | Rent and resale ranges with options. | Other projects, owner-entered listings |
| `/projects/[id]/care` | Construction stages and care tasks. | Everything (no sample file yet) |
| `/projects/[id]/deviations` | Site deviations by severity, and the site photo panel. | Real deviations, uploading a photo |
| `/projects/[id]/studio` | Design Studio: photo previews and the forms for restyle, recolour, palette and exterior. | Generating (waits on CR-15) |
| `/editor` | Room-first plan editor with checks, import and export of plan_json, plan photo or PDF preview. | Converting a drawing (waits on CR-17) |

Sample project ids: `sample-2bhk` and `sample-villa`.

## Commands

Node 22. Run from this folder.

| Command | What it does |
|---|---|
| `npm ci` | Install exactly what the lockfile says. |
| `npm run dev` | Sync the fixtures, then start the dev server. |
| `npm run build` | Sync, then a production build. |
| `npm start` | Serve the production build. |
| `npm run lint` | ESLint. |
| `npm run typecheck` | Sync, then `tsc --noEmit`. |
| `npm test` | Unit tests (runs sync first). `npx vitest run` works after one `npm run sync`. |
| `npm run e2e` (or `npx playwright test --trace off`) | Browser tests. Builds and runs `next start` on port 3200 (`E2E_PORT` changes it). |
| `npm run gen:types` | Regenerate `lib/api/types.ts` from `contracts/openapi.yaml`. Never edit that file by hand. |

## Tests

Counts are from a run on 2026-12-19.

- Unit (vitest): 197 tests in 18 files, covering `lib/**/*.test.ts` and `next.config.test.ts`. They cover plan geometry, the 3D wall splitting, the editor model, the schema check, the screen helpers and the security helpers.
- Browser (Playwright, production build, sample mode): 79 tests, 70 on desktop and 9 on a Pixel 7 profile.
  - Journeys: design, editor, walk mode, export, Vastu, quotes, budget, value, studio, site photo and change request.
  - Phone: `e2e/mobile.spec.ts` checks each main page fits a phone screen with no sideways scroll.
  - Accessibility: `e2e/a11y.spec.ts` (contrast, names, landmarks, headings, focus, keyboard use). It does not cover screen-reader wording, zoom to 400% or the 3D canvas itself.
  - Security: `e2e/security.spec.ts` (9 tests), see below.

## Folders

| Folder | Holds |
|---|---|
| `lib/plan` | plan_json types, geometry, 3D wall splitting (`mesh.ts`), the editor model (`editor.ts`), the schema check (`validate.ts`). |
| `lib/ui` | Pure helpers for the screens (quotes, budget, value, studio, forms, deviations) and `safe.ts`. |
| `lib/api` | Typed client and sample mode. `types.ts` is generated. |
| `components` | `PlanView2D`, `House3D`, and the design, cost, editor, site, studio and walk parts. |
| `app` | The routes above. |
| `e2e` | Playwright specs. |
| `scripts` | `sync-contracts.mjs`. |

## Security

Security headers (a Content-Security-Policy, nosniff, frame and referrer rules, a permissions policy, COOP and, in production, HSTS) are set in `next.config.ts`. Uploads are checked by type, size and first bytes, imports by type and size, links from data by scheme, and error text is cleaned before it is shown. A source audit test blocks risky patterns. See [SECURITY.md](./SECURITY.md) for the details and for what is left for the API side.
