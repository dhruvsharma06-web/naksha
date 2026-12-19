# Naksha deck outline

Sixteen slides. Every number is one of three kinds and is labelled: **target** (from the PRD success-metrics table; not a result), **sample data** (from a repo fixture; made up or generated on fixture plans), or **measured** (with its date and how). Nothing here says Naksha is deployed, piloted or has hit a target.

---

## 1. Naksha

- Every AI tool stops when the drawing is done. Naksha follows your house until the keys are in your hand.
- Design an Indian home with exact measurements, check it against building rules and Vastu, then follow construction and costs.
- Designed for AWS: Amazon Bedrock AgentCore, Bedrock, Step Functions, Aurora, S3 (not deployed yet).

Speaker notes: One sentence pitch from the PRD. Say up front that what we show today runs locally in sample mode, and the amber SAMPLE DATA banner is on every screen.

## 2. The problem

- Most Indian homes are built by an owner, a local contractor and a mason, with no architect on site after the plan is approved.
- Mistakes (a window in the wrong place, a missing column, a lintel at the wrong height) are found after the concrete sets.
- Owners cannot tell whether a quote for cement, steel or labour is fair.

Speaker notes: This is the PRD's problem statement. The build phase is where existing floor-plan generators, Vastu checkers and 3D walkthroughs stop helping.

## 3. The solution: three phases

- Design: a brief becomes a floor plan and a 3D model, checked against local rules and Vastu, every finding cited.
- Plan the site: Plot Scan fits the design to the real plot.
- Build: Site Watch compares site photos with the 3D model; the Cost Negotiator checks quotes against market rates and drafts counter-offers.
- Time & Care Planner, Rent & Resale and Old House to Renovation extend the same engine.

Speaker notes: Be clear about status. The design views, rule and Vastu display, BOQ, quote check, rent and resale, deviations screen and the editor are built in the web app and shown on sample data. Plot Scan and the live agents are not built in this folder.

## 4. Who it is for

- Owner-builder (primary): a family building a G+1 or G+2 home, often in a tier-2 or tier-3 city.
- Small contractor: runs two to five sites, wants fewer disputes over quality.
- Small architect or draftsperson: designs many homes, rarely visits site.
- Investor or landlord: wants to know which design choices pay back.

Speaker notes: From the PRD persona table. The demo story follows one owner-builder from a brief to a mistake caught on site.

## 5. Architecture

- Clients (web, WhatsApp) go through Cognito and API Gateway to a FastAPI service on ECS Fargate.
- Long jobs run as Step Functions workflows that call agents on Amazon Bedrock AgentCore (Strands Agents SDK).
- Bedrock models and AWS AI services do the reasoning; Aurora PostgreSQL and S3 hold everything.
- The web app is Next.js, hosted on Amplify; infrastructure is one CDK app.

Speaker notes: This is the designed architecture from the PRD. Deployment is waiting on the AWS account and is owned by the infrastructure side; do not say it is live.

## 6. plan_json: one source of truth

- The plan is JSON (rooms, walls, openings, columns in metres), not an image, so every agent reads the same thing.
- Validated in the browser against `contracts/plan.schema.json` before any import or export, and again by a Python validator.
- Every edit makes a new immutable version; nothing is edited in place.

Speaker notes: The editor and the importer both refuse a file that does not match the schema and say which path is wrong. Sample plans: a 2BHK and a G+1 villa (sample data).

## 7. 3D view and walk mode

- The 3D house is built in the browser with three.js from the plan; floor switcher, click-to-select any element.
- Walk mode lets you move inside the house; walls stop you.
- Real code, sample plans: the geometry runs on two fixture plans, not a real project. The glTF export for Site Watch is not built yet.

Speaker notes: Show the 2D tab, then 3D, then "Walk inside". On the sample 2BHK the ground floor measures 99.0 m² (sample data). The PRD target is a render in under 5 seconds on a mid-range laptop; that is a target and has not been timed in a formal test.

## 8. Rule and Vastu check with citations

- Numeric checks (a window area against the floor area, a setback) run in code; RAG supplies the rule text and the limit.
- A finding without a citation is not shown, and the screen counts how many were hidden.
- Vastu is a separate, optional score. The sample 2BHK shows 80/100 and the villa 50/100 (sample data).
- RAG eval: 50 hand-checked questions (38 from DCPR 2034, 12 from a Vastu guide). Target: 90%. Offline BM25 baseline: 40/50 (80%) on 2026-12-13.

Speaker notes: The BM25 number is an offline baseline that keeps the test harness runnable without AWS. It is not the product retriever and it did not reach the 90% target. The gap (bedroom vs habitable room, toilet vs W.C.) is what the Bedrock Knowledge Base retriever has to close.

## 9. Bill of quantities and Cost Negotiator

- The BOQ lists materials by stage (19 items for the sample 2BHK, sample data).
- The quote check compares each line of a quote with the Mumbai schedule of rates, plus or minus 15% (our assumption, stated on the screen).
- On the sample quote from a fictional vendor: 15 lines, 3 above range, 2 not checked (sample data).
- The counter-offer is a draft. It is only sent after the owner approves; in sample mode the Approve button is disabled.

Speaker notes: Show a line with the gap in rupees and percent, then the source link. The rates are the 2018 schedule, not escalated to today, and the screen says so.

## 10. Budget view, Rent and Resale

- Budget by stage: type a budget and see over or under the quoted amount. It is kept only in this browser.
- Rent and Resale gives a range with the data it is based on: on the sample 2BHK, a rent range from 24 made-up listings in a fictional locality (sample data).
- The screen says there is no licensed rent or price dataset; real use needs listings the owner has the right to use.

Speaker notes: Everything on these two screens is labelled sample. Do not read the rupee figures as market values.

## 11. Site Watch deviations and site photo upload

- The deviations screen lists each deviation with severity (stop work, fix this week, note), expected vs observed and the offset in cm.
- The photo panel previews a picked photo in the browser and shows the size it would be sent at.
- The three deviations shown are hand-written sample data; no photo was taken and no house was checked.
- The Site Watch agent and the photo upload API are on the infrastructure side and wait on AWS.

Speaker notes: This is the hero build-phase feature. Be honest: the UI is built, the vision agent is not running here.

## 12. Design Studio and plan editor

- The plan editor is room-first: add rooms by size, add doors and windows, see checks, export plan_json.
- Import a plan_json file, or preview a photo or PDF of a drawing.
- Design Studio previews room photos for restyle, recolour, palette and exterior; every Generate button is disabled until the contract changes (CR-15, CR-16, CR-17) are agreed.

Speaker notes: Converting a drawing to a plan and generating images wait on those change requests and on AWS. Nothing picked on these screens leaves the browser.

## 13. Security and accessibility

- Security headers on every response, including a Content-Security-Policy; no `X-Powered-By`.
- Uploads are checked by type, size and first bytes; imports by type and size; links from data must be http(s); error text is cleaned.
- A source audit test blocks risky code patterns; a browser test checks the headers and that pages render with the policy on.
- Accessibility checks (contrast, names, landmarks, headings, keyboard) run in the browser tests.

Speaker notes: These are front-end measures. Sign-in, server-side validation, rate limits and HTTPS at the edge are still to do on the API side; web/SECURITY.md lists them. Be careful not to say it is secure; say what is checked.

## 14. AWS services and why each one

- Cognito: sign-in with phone OTP; API Gateway and FastAPI on Fargate: the API.
- Step Functions: long jobs (design runs, photo checks).
- Bedrock AgentCore and Strands: the specialist agents; Bedrock models (Claude) for design and judgement; Amazon Nova Canvas for the Studio images.
- Bedrock Knowledge Bases: cited rule retrieval. Textract: quote reading.
- Aurora PostgreSQL and S3: data and photos. End User Messaging: WhatsApp alerts. Amplify: the web app.

Speaker notes: This is the plan, one job per service. Say which are wired up: none are deployed from this repo state.

## 15. Success metrics

| Metric | Target | Measured so far |
|---|---|---|
| Brief to first 3D plan | under 2 minutes | not measured |
| Rule findings with a correct citation | 90% or more (50-question eval) | offline BM25 baseline 40/50 (80%), 2026-12-13; not the product retriever |
| Site Watch: planted deviations caught | 80% or more | not measured |
| Site Watch: false alarms | under 1 per 10 photos | not measured |
| Cost Negotiator: overpriced items flagged | 90% or more | not measured |
| Real sites piloted | 1 or more | none |

- What is measured is test counts only: 197 web unit tests, 79 browser tests and 346 Python tests passing (run 2026-12-19, locally).

Speaker notes: The targets are the PRD's, to confirm with real data. Do not present them as results.

## 16. What is next, and what is not done

- Waiting on the AWS deployment: live API, agents on AgentCore, the real retriever, uploads and the glTF file.
- Waiting on contract changes: Studio generation and plan import (CR-15, CR-16, CR-17).
- Not done: a real pilot on a live site, real photos, real quotes, and the measured metrics above.
- Next: connect the web app to the live API, run the 50-question eval on the product retriever, test on one real build.

Speaker notes: End by repeating the honest status. The product idea is complete on paper and on sample data; the evidence from a real site is still to come.
