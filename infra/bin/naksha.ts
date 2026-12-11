import { App } from "aws-cdk-lib";
import { AuthStack } from "../lib/auth-stack";
import { BudgetStack } from "../lib/budget-stack";

const app = new App();
const env = { region: app.node.tryGetContext("region") ?? "ap-south-1" };
const raw = app.node.tryGetContext("monthlyBudgetUsd");

new BudgetStack(app, "NakshaBudget", {
  stackName: "NakshaBudget",
  env,
  monthlyBudgetUsd: raw === undefined ? NaN : Number(raw),
  budgetEmail: app.node.tryGetContext("budgetEmail"),
});

new AuthStack(app, "NakshaAuth", { stackName: "NakshaAuth", env });
