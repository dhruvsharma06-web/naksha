import { test } from "node:test";
import assert from "node:assert/strict";
import { App, Stack } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";
import { AgentsStack, modelResources } from "../lib/agents-stack";

const ENV = { region: "ap-south-1", account: "111111111111" };
const ORCH = "apac.anthropic.example-orchestrator-v1:0";
const ARCH = "anthropic.example-architect-v1:0";

function build(props: Partial<{ orchestratorModelId: string; architectModelId: string }> = {}) {
  const app = new App();
  const stack = new AgentsStack(app, "NakshaAgents", {
    env: ENV,
    orchestratorModelId: ORCH,
    architectModelId: ARCH,
    ...props,
  });
  return Template.fromStack(stack);
}

test("one AgentCore runtime from the orchestrator image, with both model ids", () => {
  const t = build();
  t.resourceCountIs("AWS::BedrockAgentCore::Runtime", 1);
  const [rt] = Object.values(t.findResources("AWS::BedrockAgentCore::Runtime")) as any[];
  const p = rt.Properties;
  assert.equal(p.AgentRuntimeName, "naksha_orchestrator");
  assert.deepEqual(p.NetworkConfiguration, { NetworkMode: "PUBLIC" });
  assert.equal(p.ProtocolConfiguration, "HTTP");
  assert.deepEqual(p.EnvironmentVariables, { ORCHESTRATOR_MODEL_ID: ORCH, ARCHITECT_MODEL_ID: ARCH });
  assert.ok(JSON.stringify(p.AgentRuntimeArtifact.ContainerConfiguration.ContainerUri).includes("ecr"));
  t.hasOutput("OrchestratorRuntimeArn", {});
});

test("runtime role: assumed only by AgentCore in this account", () => {
  const t = build();
  const roles = Object.values(t.findResources("AWS::IAM::Role")) as any[];
  assert.equal(roles.length, 1);
  const stmt = roles[0].Properties.AssumeRolePolicyDocument.Statement[0];
  assert.equal(stmt.Principal.Service, "bedrock-agentcore.amazonaws.com");
  assert.equal(stmt.Condition.StringEquals["aws:SourceAccount"], ENV.account);
  assert.ok(stmt.Condition.ArnLike["aws:SourceArn"]);
});

test("runtime role may call only the two configured models", () => {
  const t = build();
  const [policy] = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  const statements: any[] = policy.Properties.PolicyDocument.Statement;
  const bedrock = statements.filter((s) => JSON.stringify(s.Action).includes("bedrock:"));
  assert.equal(bedrock.length, 1);
  assert.deepEqual(bedrock[0].Action, ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]);
  const resources = JSON.stringify(bedrock[0].Resource);
  assert.ok(resources.includes(`inference-profile/${ORCH}`));
  assert.ok(resources.includes("foundation-model/anthropic.example-orchestrator-v1:0"));
  assert.ok(resources.includes(`foundation-model/${ARCH}`));
  assert.ok(!resources.includes("foundation-model/*"), "no wildcard models");
  for (const s of statements) {
    const actions = [s.Action].flat();
    assert.ok(!actions.some((a: string) => a === "*" || a.endsWith(":*")), `broad action ${actions}`);
  }
  const star = statements.filter((s) => s.Resource === "*").map((s) => s.Action);
  assert.deepEqual(star, ["ecr:GetAuthorizationToken"]);
});

test("model resources: foundation model vs inference profile", () => {
  const stack = new Stack(new App(), "S", { env: ENV });
  assert.deepEqual(modelResources(stack, "anthropic.m-v1:0").length, 1);
  const profile = modelResources(stack, "global.anthropic.m-v1:0");
  assert.equal(profile.length, 2);
  assert.ok(profile[0].includes(":111111111111:inference-profile/global.anthropic.m-v1:0"));
  assert.ok(profile[1].endsWith("::foundation-model/anthropic.m-v1:0"));
});

test("bad model ids are refused at synth time", () => {
  for (const bad of ["", "*", "anthropic.*", "x".repeat(200), "Anthropic Model"]) {
    assert.throws(() => build({ architectModelId: bad }), /must be a Bedrock model id/, bad);
  }
});

test("the image build sees only what the Dockerfile copies", () => {
  const app = new App();
  const stack = new AgentsStack(app, "A", { env: ENV, orchestratorModelId: ORCH, architectModelId: ARCH });
  const asset = app.synth().getStackArtifact(stack.artifactId).assembly.directory;
  const fs = require("node:fs") as typeof import("node:fs");
  const dirs = fs.readdirSync(asset).filter((d: string) => d.startsWith("asset."));
  assert.equal(dirs.length, 1);
  const root = require("node:path").join(asset, dirs[0]);
  const top = fs.readdirSync(root).sort();
  assert.deepEqual(top, ["agents", "contracts", "fixtures", "pyproject.toml", "uv.lock"]);
  const walk = (d: string): string[] =>
    fs.readdirSync(d, { withFileTypes: true }).flatMap((e: any) =>
      e.isDirectory() ? walk(require("node:path").join(d, e.name)) : [require("node:path").join(d, e.name)],
    );
  const files = walk(root);
  assert.ok(files.some((f) => f.endsWith("Dockerfile")));
  assert.ok(files.some((f) => f.endsWith("orchestrator.py")));
  assert.ok(!files.some((f) => /[\/]tests[\/]|__pycache__|\.env/.test(f)), "no tests, caches or env files");
});
