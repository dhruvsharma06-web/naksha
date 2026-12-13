import { App } from "aws-cdk-lib";
import { AgentsStack } from "../lib/agents-stack";
import { ApiEdgeStack } from "../lib/api-edge-stack";
import { ApiStack } from "../lib/api-stack";
import { AuthStack } from "../lib/auth-stack";
import { BudgetStack } from "../lib/budget-stack";
import { DataStack } from "../lib/data-stack";

const app = new App();
const env = { region: app.node.tryGetContext("region") ?? "ap-south-1" };
const raw = app.node.tryGetContext("monthlyBudgetUsd");

new BudgetStack(app, "NakshaBudget", {
  stackName: "NakshaBudget",
  env,
  monthlyBudgetUsd: raw === undefined ? NaN : Number(raw),
  budgetEmail: app.node.tryGetContext("budgetEmail"),
});

const auth = new AuthStack(app, "NakshaAuth", { stackName: "NakshaAuth", env });

// S1.2b: deployed only when both Bedrock model ids are given, e.g.
//   -c orchestratorModelId=<id> -c architectModelId=<id>
const orchestratorModelId = app.node.tryGetContext("orchestratorModelId");
const architectModelId = app.node.tryGetContext("architectModelId");
let agents: AgentsStack | undefined;
if (orchestratorModelId || architectModelId) {
  agents = new AgentsStack(app, "NakshaAgents", {
    stackName: "NakshaAgents",
    env,
    orchestratorModelId,
    architectModelId,
  });
}

// API on Fargate behind CloudFront: deployed only with -c api=1 (it costs money while it runs).
// Optional: -c corsOrigins=https://app.example.com,https://other.example.com
if (app.node.tryGetContext("api") === "1") {
  const cors = app.node.tryGetContext("corsOrigins");
  const corsOrigins = typeof cors === "string" && cors ? cors.split(",").map((o) => o.trim()) : [];
  // Site photos; kept even if the API stack is deleted.
  const data = new DataStack(app, "NakshaData", { stackName: "NakshaData", env, corsOrigins });
  // CloudFront WAF must be in us-east-1; the API stack reads its ARN across regions.
  const edge = new ApiEdgeStack(app, "NakshaApiEdge", {
    stackName: "NakshaApiEdge",
    env: { region: "us-east-1" },
    crossRegionReferences: true,
  });
  new ApiStack(app, "NakshaApi", {
    stackName: "NakshaApi",
    env,
    crossRegionReferences: true,
    webAclArn: edge.webAcl.attrArn,
    userPoolId: auth.userPool.userPoolId,
    userPoolClientId: auth.webClient.userPoolClientId,
    orchestratorRuntimeArn: agents?.runtime.attrAgentRuntimeArn,
    corsOrigins,
    photosBucket: data.photosBucket,
  });
}
