import { App } from "aws-cdk-lib";
import { BudgetStack } from "../lib/budget-stack";

const app = new App();
const raw = app.node.tryGetContext("monthlyBudgetUsd");

new BudgetStack(app, "NakshaBudget", {
  stackName: "NakshaBudget",
  env: { region: app.node.tryGetContext("region") ?? "ap-south-1" },
  monthlyBudgetUsd: raw === undefined ? NaN : Number(raw),
  budgetEmail: app.node.tryGetContext("budgetEmail"),
});
