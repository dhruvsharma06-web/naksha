import { App } from "aws-cdk-lib";
import { AgentsStack } from "../lib/agents-stack";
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

// S1.2b: deployed only when both Bedrock model ids are given, e.g.
//   -c orchestratorModelId=<id> -c architectModelId=<id>
const orchestratorModelId = app.node.tryGetContext("orchestratorModelId");
const architectModelId = app.node.tryGetContext("architectModelId");
if (orchestratorModelId || architectModelId) {
  new AgentsStack(app, "NakshaAgents", {
    stackName: "NakshaAgents",
    env,
    orchestratorModelId,
    architectModelId,
  });
}
