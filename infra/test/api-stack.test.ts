import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { App } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";
import { API_PORT, ApiStack, ApiStackProps, ORIGIN_HEADER, VPC_ORIGIN_SG } from "../lib/api-stack";
import { ApiEdgeStack } from "../lib/api-edge-stack";
import { DataStack } from "../lib/data-stack";

const ENV = { region: "ap-south-1", account: "111111111111" };
const RUNTIME = "arn:aws:bedrock-agentcore:ap-south-1:111111111111:runtime/naksha_orchestrator-abc123";

function make(props: Partial<ApiStackProps> = {}) {
  const app = new App();
  const stack = new ApiStack(app, "NakshaApi", {
    env: ENV,
    userPoolId: "ap-south-1_pool",
    userPoolClientId: "client123",
    orchestratorRuntimeArn: RUNTIME,
    corsOrigins: ["https://app.example.com"],
    webAclArn: "arn:aws:wafv2:us-east-1:111111111111:global/webacl/naksha/abc",
    ...props,
  });
  return { app, stack, t: Template.fromStack(stack) };
}

const one = (t: Template, type: string): any => {
  const all = Object.values(t.findResources(type)) as any[];
  assert.equal(all.length, 1, `exactly one ${type}`);
  return all[0].Properties;
};

test("exactly one Fargate task, arm64, never two copies at once", () => {
  const { t } = make();
  const svc = one(t, "AWS::ECS::Service");
  assert.equal(svc.DesiredCount, 1);
  assert.deepEqual(svc.DeploymentConfiguration.MinimumHealthyPercent, 0);
  assert.deepEqual(svc.DeploymentConfiguration.MaximumPercent, 100);
  assert.equal(svc.DeploymentConfiguration.DeploymentCircuitBreaker.Rollback, true);
  assert.equal(svc.NetworkConfiguration.AwsvpcConfiguration.AssignPublicIp, "ENABLED");
  const task = one(t, "AWS::ECS::TaskDefinition");
  assert.equal(task.RuntimePlatform.CpuArchitecture, "ARM64");
  assert.equal(task.ContainerDefinitions.length, 1);
  assert.equal(task.ContainerDefinitions[0].PortMappings[0].ContainerPort, API_PORT);
});

test("no NAT gateway; load balancer is internal in subnets with no internet route", () => {
  const { t } = make();
  t.resourceCountIs("AWS::EC2::NatGateway", 0);
  const alb = one(t, "AWS::ElasticLoadBalancingV2::LoadBalancer");
  assert.equal(alb.Scheme, "internal");
  const attrs = Object.fromEntries(alb.LoadBalancerAttributes.map((a: any) => [a.Key, a.Value]));
  assert.equal(attrs["routing.http.drop_invalid_header_fields.enabled"], "true");
  const subnets = JSON.stringify(alb.Subnets);
  assert.ok(subnets.includes("internal"), subnets);
  assert.ok(!subnets.includes("public"), subnets);
});

test("security groups: CloudFront origin SG -> LB :80 -> task :8000; task out on 443 only", () => {
  const { t } = make();
  const sgs = Object.values(t.findResources("AWS::EC2::SecurityGroup")) as any[];
  const lb = sgs.find((s) => s.Properties.GroupDescription.startsWith("Internal API load balancer")).Properties;
  assert.equal(lb.SecurityGroupIngress, undefined, "no CIDR ingress on the load balancer");
  const ingressAll = t.findResources("AWS::EC2::SecurityGroupIngress");
  const toLb = Object.values(ingressAll).filter((i: any) => i.Properties.FromPort === 80) as any[];
  assert.equal(toLb.length, 1);
  assert.deepEqual(toLb[0].Properties.SourceSecurityGroupId["Fn::GetAtt"][1], "SecurityGroups.0.GroupId");
  const lookups = t.findResources("Custom::AWS");
  const [lookupId, lookup] = Object.entries(lookups)[0] as [string, any];
  assert.equal(toLb[0].Properties.SourceSecurityGroupId["Fn::GetAtt"][0], lookupId);
  const call = JSON.parse(JSON.stringify(lookup.Properties.Update));
  const callText = JSON.stringify(call);
  assert.ok(callText.includes("describeSecurityGroups") && callText.includes(`${VPC_ORIGIN_SG}*`), callText);
  assert.ok(lookup.DependsOn.some((d: string) => d.startsWith("Cdn")), "looked up after the VPC origin exists");
  assert.ok(lookup.DependsOn.some((d: string) => d.startsWith("AlbOrigin")), "after the VPC origin itself");
  assert.ok(callText.includes("AlbOrigin"), "the lookup carries the VPC origin id, so it reruns for a new origin");
  const task = sgs.find((s) => s.Properties.GroupDescription.startsWith("API task")).Properties;
  assert.deepEqual(
    task.SecurityGroupEgress.map((e: any) => [e.CidrIp, e.FromPort, e.ToPort]),
    [["0.0.0.0/0", 443, 443]],
  );
  assert.equal(task.SecurityGroupIngress ?? undefined, undefined, "ingress only via the separate LB rule");
  const ingress = Object.values(t.findResources("AWS::EC2::SecurityGroupIngress")) as any[];
  const toTask = ingress.filter((i) => i.Properties.FromPort === API_PORT);
  assert.equal(toTask.length, 1);
  assert.ok(toTask[0].Properties.SourceSecurityGroupId, "from the LB security group only");
  for (const i of ingress) assert.notEqual(i.Properties.CidrIp, "0.0.0.0/0");
});

test("load balancer answers 403 unless the request carries the origin header from Secrets Manager", () => {
  const { t } = make();
  const listener = one(t, "AWS::ElasticLoadBalancingV2::Listener");
  assert.equal(listener.DefaultActions[0].Type, "fixed-response");
  assert.equal(listener.DefaultActions[0].FixedResponseConfig.StatusCode, "403");
  const rule = one(t, "AWS::ElasticLoadBalancingV2::ListenerRule");
  const cond = rule.Conditions[0];
  assert.equal(cond.Field, "http-header");
  assert.equal(cond.HttpHeaderConfig.HttpHeaderName, ORIGIN_HEADER);
  const want = JSON.stringify(cond.HttpHeaderConfig.Values[0]);
  assert.ok(want.includes("{{resolve:secretsmanager:"), "value resolved at deploy, never a literal");
  const dist = one(t, "AWS::CloudFront::Distribution").DistributionConfig;
  const hdr = dist.Origins[0].OriginCustomHeaders;
  assert.equal(hdr.length, 1);
  assert.equal(hdr[0].HeaderName, ORIGIN_HEADER);
  assert.equal(JSON.stringify(hdr[0].HeaderValue), want, "CloudFront sends the value the LB requires");
  const secret = one(t, "AWS::SecretsManager::Secret");
  assert.equal(secret.GenerateSecretString.PasswordLength, 48);
});

test("CloudFront: HTTPS only, no caching, all methods, VPC origin to the LB", () => {
  const { t } = make();
  const dist = one(t, "AWS::CloudFront::Distribution").DistributionConfig;
  const b = dist.DefaultCacheBehavior;
  assert.equal(b.ViewerProtocolPolicy, "https-only");
  assert.equal(b.AllowedMethods.length, 7);
  assert.equal(b.CachePolicyId, "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"); // Managed-CachingDisabled
  assert.equal(b.OriginRequestPolicyId, "b689b0a8-53d0-40ab-baf2-68738e2966ac"); // AllViewerExceptHostHeader
  assert.ok(dist.Origins[0].VpcOriginConfig, "VPC origin");
  t.resourceCountIs("AWS::CloudFront::VpcOrigin", 1);
  assert.equal(dist.WebACLId, "arn:aws:wafv2:us-east-1:111111111111:global/webacl/naksha/abc");
  t.hasOutput("ApiUrl", {});
});

test("task role: assumed by ECS tasks in this account; may only invoke the orchestrator runtime", () => {
  const { t } = make();
  const roles = Object.values(t.findResources("AWS::IAM::Role")) as any[];
  const task = roles.find((r) => r.Properties.Description?.startsWith("Naksha API task")).Properties;
  const trust = task.AssumeRolePolicyDocument.Statement[0];
  assert.equal(trust.Principal.Service, "ecs-tasks.amazonaws.com");
  assert.equal(trust.Condition.StringEquals["aws:SourceAccount"], ENV.account);
  const policies = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  const mine = policies.filter((p) => JSON.stringify(p.Properties.Roles).includes("TaskRole"));
  assert.equal(mine.length, 1);
  assert.deepEqual(mine[0].Properties.PolicyDocument.Statement, [
    {
      Action: "bedrock-agentcore:InvokeAgentRuntime",
      Effect: "Allow",
      Resource: [RUNTIME, `${RUNTIME}/*`],
    },
  ]);
});

test("without a runtime ARN the task role has no permissions and the API uses fixtures", () => {
  const { t } = make({ orchestratorRuntimeArn: undefined });
  const policies = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  assert.ok(!policies.some((p) => JSON.stringify(p.Properties.Roles).includes("TaskRole")));
  const env = one(t, "AWS::ECS::TaskDefinition").ContainerDefinitions[0].Environment;
  assert.ok(!env.some((e: any) => e.Name === "ORCHESTRATOR_RUNTIME_ARN"));
});

test("container environment: prod mode, Cognito ids, public URL; never dev auth or secrets", () => {
  const { t } = make();
  const c = one(t, "AWS::ECS::TaskDefinition").ContainerDefinitions[0];
  const env = Object.fromEntries(c.Environment.map((e: any) => [e.Name, e.Value]));
  assert.equal(env.NAKSHA_ENV, "prod");
  assert.equal(env.COGNITO_USER_POOL_ID, "ap-south-1_pool");
  assert.equal(env.COGNITO_CLIENT_ID, "client123");
  assert.equal(env.ORCHESTRATOR_RUNTIME_ARN, RUNTIME);
  assert.equal(env.NAKSHA_CORS_ORIGINS, "https://app.example.com");
  assert.ok(JSON.stringify(env.NAKSHA_PUBLIC_BASE_URL).includes("DomainName"));
  for (const name of Object.keys(env)) {
    assert.ok(!/DEV_AUTH|SMOKE|SECRET|PASSWORD|KEY/.test(name), `unexpected env ${name}`);
  }
  assert.equal(c.Secrets, undefined);
});

test("bad CORS origins are refused at synth time", () => {
  for (const bad of ["http://app.example.com", "https://app.example.com/", "*", "https://a.com/path", ""]) {
    assert.throws(() => make({ corsOrigins: [bad] }), /corsOrigins/, bad);
  }
});

test("the image build sees only what the Dockerfile copies", () => {
  const { app, stack } = make();
  const dir = app.synth().getStackArtifact(stack.artifactId).assembly.directory;
  const assets = fs.readdirSync(dir).filter((d) => d.startsWith("asset."));
  const roots = assets.map((a) => path.join(dir, a)).filter((r) => fs.existsSync(path.join(r, "api", "Dockerfile")));
  assert.equal(roots.length, 1);
  assert.deepEqual(fs.readdirSync(roots[0]).sort(), ["agents", "api", "contracts", "fixtures", "pyproject.toml", "uv.lock"]);
  const walk = (d: string): string[] =>
    fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
      e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)],
    );
  const files = walk(roots[0]);
  assert.ok(files.some((f) => f.endsWith(path.join("api", "main.py"))));
  assert.ok(!files.some((f) => /[\/\\]tests[\/\\]|__pycache__|\.env/.test(f)), "no tests, caches or env files");
});

test("API logs are kept for a month and survive stack deletion", () => {
  const { t } = make();
  const groups = t.findResources("AWS::Logs::LogGroup");
  const api = Object.values(groups) as any[];
  assert.equal(api.length, 1);
  assert.equal(api[0].Properties.RetentionInDays, 30);
  assert.equal(api[0].DeletionPolicy, "Retain");
});

function edge(props: { requestsPer5MinPerIp?: number; region?: string } = {}) {
  const stack = new ApiEdgeStack(new App(), "NakshaApiEdge", {
    env: { region: props.region ?? "us-east-1", account: ENV.account },
    requestsPer5MinPerIp: props.requestsPer5MinPerIp,
  });
  return Template.fromStack(stack);
}

test("edge WAF: CloudFront scope, per-IP rate limit first, AWS managed rules after", () => {
  const acl = one(edge(), "AWS::WAFv2::WebACL");
  assert.equal(acl.Scope, "CLOUDFRONT");
  assert.deepEqual(acl.DefaultAction, { Allow: {} });
  const rules = [...acl.Rules].sort((a: any, b: any) => a.Priority - b.Priority);
  assert.deepEqual(rules.map((r: any) => r.Name), ["rate-per-ip", "aws-common", "aws-known-bad-inputs"]);
  assert.deepEqual(rules[0].Action, { Block: {} });
  assert.deepEqual(rules[0].Statement.RateBasedStatement, { Limit: 1000, AggregateKeyType: "IP" });
  const common = rules[1].Statement.ManagedRuleGroupStatement;
  assert.equal(common.Name, "AWSManagedRulesCommonRuleSet");
  assert.deepEqual(common.RuleActionOverrides, [{ Name: "SizeRestrictions_BODY", ActionToUse: { Count: {} } }]);
  for (const r of rules.slice(1)) assert.deepEqual(r.OverrideAction, { None: {} }, "managed rules block, not count");
});

test("edge WAF refuses other regions and silly rate limits", () => {
  assert.throws(() => edge({ region: "ap-south-1" }), /us-east-1/);
  for (const bad of [0, 9, 1.5, 100001]) {
    assert.throws(() => edge({ requestsPer5MinPerIp: bad }), /requestsPer5MinPerIp/, String(bad));
  }
  const acl = one(edge({ requestsPer5MinPerIp: 300 }), "AWS::WAFv2::WebACL");
  assert.equal(acl.Rules.find((r: any) => r.Name === "rate-per-ip").Statement.RateBasedStatement.Limit, 300);
});

test("photos bucket: the task may only PutObject under projects/ and gets the bucket name", () => {
  const app = new App();
  const data = new DataStack(app, "NakshaData", { env: ENV });
  const stack = new ApiStack(app, "NakshaApi", {
    env: ENV,
    userPoolId: "ap-south-1_pool",
    userPoolClientId: "client123",
    photosBucket: data.photosBucket,
  });
  const t = Template.fromStack(stack);
  const policies = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  const mine = policies.filter((p) => JSON.stringify(p.Properties.Roles).includes("TaskRole"));
  assert.equal(mine.length, 1);
  const stmts = mine[0].Properties.PolicyDocument.Statement;
  assert.equal(stmts.length, 1, "no runtime ARN given: only the photo statement");
  assert.equal(stmts[0].Action, "s3:PutObject");
  assert.equal(stmts[0].Effect, "Allow");
  assert.ok(JSON.stringify(stmts[0].Resource).endsWith('"/projects/*"]]}'), JSON.stringify(stmts[0].Resource));
  const env = one(t, "AWS::ECS::TaskDefinition").ContainerDefinitions[0].Environment;
  assert.ok(JSON.stringify(env.find((e: any) => e.Name === "NAKSHA_PHOTOS_BUCKET")).includes("NakshaData"));
});

test("without a photos bucket the task role has no S3 rights and the API keeps the stub", () => {
  const { t } = make();
  assert.ok(!JSON.stringify(t.findResources("AWS::IAM::Policy")).includes("s3:"));
  const env = one(t, "AWS::ECS::TaskDefinition").ContainerDefinitions[0].Environment;
  assert.ok(!env.some((e: any) => e.Name === "NAKSHA_PHOTOS_BUCKET"));
});
