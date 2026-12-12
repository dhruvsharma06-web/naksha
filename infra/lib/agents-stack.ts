import * as path from "node:path";
import { CfnOutput, Stack, StackProps, Tags } from "aws-cdk-lib";
import * as agentcore from "aws-cdk-lib/aws-bedrockagentcore";
import * as ecrAssets from "aws-cdk-lib/aws-ecr-assets";
import * as iam from "aws-cdk-lib/aws-iam";
import { Construct } from "constructs";

/** Bedrock geographic inference-profile prefixes ("apac.anthropic..." etc). */
const PROFILE_PREFIXES = ["apac.", "us.", "eu.", "global.", "jp.", "au.", "ca."];

export interface AgentsStackProps extends StackProps {
  /** Bedrock model or inference-profile id for the orchestrator (ORCHESTRATOR_MODEL_ID). */
  readonly orchestratorModelId: string;
  /** Bedrock model or inference-profile id for the Architect (ARCHITECT_MODEL_ID). */
  readonly architectModelId: string;
}

/**
 * The resources the runtime role may invoke for one model id: the foundation model, or for an
 * inference profile the profile plus the foundation model it routes to (in any region).
 */
export function modelResources(stack: Stack, modelId: string): string[] {
  const p = stack.partition;
  const prefix = PROFILE_PREFIXES.find((x) => modelId.startsWith(x));
  if (!prefix) {
    return [`arn:${p}:bedrock:${stack.region}::foundation-model/${modelId}`];
  }
  return [
    `arn:${p}:bedrock:${stack.region}:${stack.account}:inference-profile/${modelId}`,
    `arn:${p}:bedrock:*::foundation-model/${modelId.slice(prefix.length)}`,
  ];
}

const MODEL_ID = /^[a-z0-9][a-z0-9.:_-]{2,127}$/;

/**
 * S1.2b: the orchestrator (with the Architect) on Bedrock AgentCore Runtime, from the image in
 * agents/orchestrator/Dockerfile. The runtime role can pull its image, write its logs and call
 * the two configured models, nothing else. The API calls it with ORCHESTRATOR_RUNTIME_ARN.
 */
export class AgentsStack extends Stack {
  readonly runtime: agentcore.CfnRuntime;
  readonly role: iam.Role;

  constructor(scope: Construct, id: string, props: AgentsStackProps) {
    super(scope, id, props);
    for (const [name, value] of Object.entries({
      orchestratorModelId: props.orchestratorModelId,
      architectModelId: props.architectModelId,
    })) {
      if (!MODEL_ID.test(value ?? "")) throw new Error(`${name} must be a Bedrock model id`);
    }

    const repoRoot = path.join(__dirname, "..", "..", "..");
    const image = new ecrAssets.DockerImageAsset(this, "OrchestratorImage", {
      directory: repoRoot,
      file: "agents/orchestrator/Dockerfile",
      platform: ecrAssets.Platform.LINUX_ARM64,
      // Only the files the Dockerfile copies; never .env, .git or node_modules.
      exclude: ["**", "!pyproject.toml", "!uv.lock", "!agents/**", "!contracts/**", "!fixtures/**", "!agents/orchestrator/Dockerfile", "**/__pycache__/**", "**/tests/**", "**/.env*"],
    });

    this.role = new iam.Role(this, "RuntimeRole", {
      assumedBy: new iam.ServicePrincipal("bedrock-agentcore.amazonaws.com", {
        conditions: {
          StringEquals: { "aws:SourceAccount": this.account },
          ArnLike: { "aws:SourceArn": `arn:${this.partition}:bedrock-agentcore:${this.region}:${this.account}:*` },
        },
      }),
      description: "Naksha orchestrator runtime: pull image, write logs, call two models",
    });
    image.repository.grantPull(this.role);
    this.role.addToPolicy(
      new iam.PolicyStatement({
        actions: ["ecr:GetAuthorizationToken"],
        resources: ["*"], // no resource-level permissions for this action
      }),
    );
    this.role.addToPolicy(
      new iam.PolicyStatement({
        actions: ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"],
        resources: [
          `arn:${this.partition}:logs:${this.region}:${this.account}:log-group:/aws/bedrock-agentcore/runtimes/*`,
          `arn:${this.partition}:logs:${this.region}:${this.account}:log-group:/aws/bedrock-agentcore/runtimes/*:log-stream:*`,
        ],
      }),
    );
    const models = [...new Set([props.orchestratorModelId, props.architectModelId])];
    this.role.addToPolicy(
      new iam.PolicyStatement({
        actions: ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
        resources: [...new Set(models.flatMap((m) => modelResources(this, m)))],
      }),
    );

    this.runtime = new agentcore.CfnRuntime(this, "Orchestrator", {
      agentRuntimeName: "naksha_orchestrator",
      description: "Naksha orchestrator and Architect (brief -> validated plan_json)",
      agentRuntimeArtifact: { containerConfiguration: { containerUri: image.imageUri } },
      // No authorizerConfiguration on purpose: callers must sign with IAM (SigV4) and hold
      // bedrock-agentcore:InvokeAgentRuntime on this runtime ARN. PUBLIC is reachability only.
      networkConfiguration: { networkMode: "PUBLIC" },
      protocolConfiguration: "HTTP",
      roleArn: this.role.roleArn,
      environmentVariables: {
        ORCHESTRATOR_MODEL_ID: props.orchestratorModelId,
        ARCHITECT_MODEL_ID: props.architectModelId,
      },
    });
    this.runtime.node.addDependency(this.role);

    Tags.of(this).add("project", "naksha");
    // Value for the API's ORCHESTRATOR_RUNTIME_ARN (not a secret).
    new CfnOutput(this, "OrchestratorRuntimeArn", { value: this.runtime.attrAgentRuntimeArn });
  }
}
