# infra

AWS CDK (TypeScript). Stack `NakshaBudget`: monthly cost budget with email alerts
(ACTUAL 50/80/100%, FORECASTED 100%). Default region `ap-south-1` (override with `-c region=...`).

## Offline (no AWS credentials needed)

    npm ci
    npm test
    npx cdk synth -c budgetEmail=you@example.com -c monthlyBudgetUsd=100

`budgetEmail` and `monthlyBudgetUsd` (> 0) are required; synth fails with a clear error otherwise.

## Deploy (Dhruv, with own credentials; never run in CI)

    npx cdk bootstrap aws://ACCOUNT/ap-south-1
    npx cdk deploy NakshaBudget -c budgetEmail=... -c monthlyBudgetUsd=...
