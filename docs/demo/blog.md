# Naksha: a house plan that does not stop at the drawing

*Draft. Status: runs locally in sample mode; not deployed. Every figure from a fixture is labelled as sample data, and the success metrics are targets, not results.*

## The mistake you find after the concrete sets

Picture a family building a two-storey house on their own plot in a tier-2 city. There is a local contractor and a mason, and no architect on site once the plan is approved. Three weeks later someone notices that a column has moved by a hand's width, or that a door opening is where the plan said a wall would be. By then the concrete has set. Fixing it is costly, and the owner cannot tell whether the repair quote is fair.

Plenty of tools turn a few words into a floor plan, check a Vastu direction or spin a 3D walkthrough. Almost none of them stay with the owner after the drawing is done. That is the gap Naksha is built for. Its pitch is one line: every AI tool stops when the drawing is done; Naksha follows your house until the keys are in your hand.

## What Naksha does

Naksha is one platform with three phases.

**Design.** A brief in Hindi or English becomes a floor plan and a 3D model. The plan is checked against local building rules (Mumbai first) and, separately, against Vastu guidance. Every finding cites the rule it comes from.

**Plan the site.** Plot Scan is meant to fit the design to the real plot.

**Build.** Site Watch compares weekly site photos with the 3D model and flags deviations. The Cost Negotiator checks each quote against market rates and drafts a counter-offer. A planner estimates how long the work will take and what upkeep each part of the house needs later.

The web app in this repository shows most of that on sample data: two example plans (a 2BHK and a G+1 villa), their findings, a bill of quantities, a checked quote, a rent and resale range, a list of deviations, a design studio and a plan editor.

## How it is built on AWS

The design in the product requirements document gives each AWS service one job.

- Amazon Cognito signs people in, and API Gateway fronts a FastAPI service on ECS Fargate.
- AWS Step Functions run the long jobs, such as a design run or a photo check.
- The specialist agents are written with the Strands Agents SDK and run on Amazon Bedrock AgentCore. Bedrock models, including Claude for design reasoning and image understanding, do the thinking; Amazon Nova Canvas is planned for the Design Studio images.
- Amazon Bedrock Knowledge Bases retrieve rule text for the cited findings.
- Amazon Textract reads quotes, Aurora PostgreSQL and S3 hold the data and the photos, and AWS End User Messaging carries WhatsApp alerts.
- The web app is Next.js on Amplify, and one CDK app describes the infrastructure.

Be clear about status: that is the plan. The infrastructure is owned by the other half of the team and is not deployed from what this repository shows. What exists today is the contract, the agents' Python code and tests, and the web app running against fixtures.

## Three engineering details

### One plan, in exact measurements

The plan is a JSON document called plan_json: rooms, walls, openings and columns in metres. It is the single source of truth. The 2D drawing, the 3D house, the rule checks, the bill of quantities and the editor all read the same data.

Because every part trusts it, the web app validates it in the browser against the same JSON schema the backend uses. If you import a file that does not match, the editor tells you which path is wrong rather than loading half a plan. While hardening the app we found the schema validator compiled itself in the browser with generated code, which a strict Content-Security-Policy forbids. It is now compiled ahead of time at build. Overlap and reachability checks stay with the Python validator on the server.

### No citation, no finding

A rule checker that is sometimes wrong is worse than none if it sounds sure of itself. So Naksha's rule is that numbers come from code and words come from sources. A window area against a floor area is computed; the limit and the clause that sets it are retrieved. A finding with no clause is not shown, and the screen counts how many were hidden so nobody mistakes silence for a clean bill of health.

To keep that honest there is a 50-question evaluation set, checked by hand against the source PDFs: 38 questions on the Mumbai development rules and 12 on a Vastu guide. The target is that 90% of questions find the right clause in the top five results. So far the only measurement is an offline keyword baseline (BM25), which scored 40 of 50 (80%) on 2026-12-13. That baseline is not the product retriever and it misses the target. It fails where a homeowner's words differ from the regulation's: "bedroom" against "habitable room", "toilet" against "W.C.". Closing that gap is the job of the real retriever, and the number has to be measured again when it exists.

### A quote check that cannot send anything

The Cost Negotiator reads a contractor's quote line by line and compares each line with a schedule of rates. On the sample quote from a fictional vendor, 3 of 15 lines are above the allowed band, 2 could not be checked and one has a quantity above the bill of quantities (all sample data). The band is the schedule rate plus or minus 15%. That band is our assumption, and the screen says so, and it also says the rates come from the 2018 schedule and are not raised to today's prices.

The counter-offer it drafts is a draft. Nothing goes to a contractor or vendor without an approval record from the owner. In sample mode the Approve button is disabled and the page says the message is not sent anywhere.

## Security and accessibility

Front-end security was added as a separate step. Every response carries security headers, including a Content-Security-Policy that allows only this site, the API and S3 uploads. File picks are checked three ways: the declared type, the size, and the first bytes of the file, so a renamed program does not pass as a JPEG. Links that come from data must be http or https, or they are shown as plain text. Error messages from a server are cleaned and shortened before they appear. A source audit test fails if someone adds a risky pattern such as raw HTML injection, a console call or an eval.

This is not a claim that the app is secure. Sign-in, server-side validation, ownership checks, rate limits and HTTPS at the edge belong to the API side and are not done yet. The web folder lists what is left.

Accessibility checks run in the browser tests too: text contrast, names for fields and buttons, landmarks, heading order, a visible focus mark and keyboard use of the plan. They do not cover screen-reader wording or the 3D canvas.

## What is real and what is sample

Real, and tested: the plan geometry and the editor, the schema check, the 3D house and walk mode (running on two fixture plans), the rule and Vastu display, the quote check logic, the screens for each feature, and the security and accessibility checks. On 2026-12-19, a local run passed 197 web unit tests, 79 browser tests and 346 Python tests.

Sample: every plan, finding, rate comparison, rent range and deviation you see in the app. The deviations are written by hand, no photo was taken and no house was checked. The rent and resale ranges come from 24 made-up listings in a fictional locality. The amber SAMPLE DATA banner stays on every page until the app is pointed at the live API.

Not done: the deployed backend, the live agents, the real retriever, uploads to S3, a pilot on a real building, and any measured result for the main targets (caught deviations, false alarms, flagged overpricing).

## What is next

Connect the web app to the live API once the AWS deployment is up. Run the 50-question evaluation on the product retriever and report the number whatever it is. Put real site photos and real quotes through Site Watch and the Cost Negotiator on at least one live build, and only then say what they catch.

## Sample data note

Figures about the sample 2BHK, the sample quote, the sample deviations and the rent and resale range come from fixtures in the repository and are not real projects, prices or rents. The 80% retrieval figure is an offline baseline measured on 2026-12-13. The 90%, 80% and under-2-minutes figures are product targets from the requirements document, not results.
