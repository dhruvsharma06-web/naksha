# infra

AWS CDK (TypeScript). Default region `ap-south-1` (override with `-c region=...`).

- `NakshaBudget`: monthly cost budget with email alerts (ACTUAL 50/80/100%, FORECASTED 100%).
- `NakshaAuth`: Cognito user pool `naksha-users` (phone sign-in, SMS one-time code, USER_AUTH
  flow) and public app client `naksha-web`. Outputs `UserPoolId` and `UserPoolClientId`, which
  go into the API's `COGNITO_USER_POOL_ID` and `COGNITO_CLIENT_ID`.

## Offline (no AWS credentials needed)

    npm ci
    npm test
    npx cdk synth -c budgetEmail=you@example.com -c monthlyBudgetUsd=100

`budgetEmail` and `monthlyBudgetUsd` (> 0) are required; synth fails with a clear error otherwise.

## Deploy (Dhruv, with own credentials; never run in CI)

    npx cdk bootstrap aws://ACCOUNT/ap-south-1
    npx cdk deploy NakshaBudget -c budgetEmail=... -c monthlyBudgetUsd=...
    npx cdk deploy NakshaAuth -c budgetEmail=... -c monthlyBudgetUsd=...

Before real users sign in with SMS: leave the SNS SMS sandbox, raise the SNS SMS spend limit,
and register the sender ID and message template on India's DLT platform (see
docs/decisions.md). In the sandbox, codes only reach phone numbers verified in SNS.
