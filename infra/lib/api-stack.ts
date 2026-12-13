import * as path from "node:path";
import { CfnOutput, Duration, RemovalPolicy, Stack, StackProps, Tags } from "aws-cdk-lib";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import * as ecrAssets from "aws-cdk-lib/aws-ecr-assets";
import * as ecs from "aws-cdk-lib/aws-ecs";
import * as elbv2 from "aws-cdk-lib/aws-elasticloadbalancingv2";
import * as iam from "aws-cdk-lib/aws-iam";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as secretsmanager from "aws-cdk-lib/aws-secretsmanager";
import * as cr from "aws-cdk-lib/custom-resources";
import { Construct } from "constructs";

export const API_PORT = 8000;
/** Header CloudFront adds to every origin request; the load balancer refuses requests without it. */
export const ORIGIN_HEADER = "X-Origin-Verify";
/** Name prefix of the security group CloudFront creates for a VPC origin (AWS-managed). */
export const VPC_ORIGIN_SG = "CloudFront-VPCOrigins-Service-SG";

export interface ApiStackProps extends StackProps {
  /** Cognito user pool id and web client id (NakshaAuth outputs). */
  readonly userPoolId: string;
  readonly userPoolClientId: string;
  /** AgentCore runtime ARN of the orchestrator (NakshaAgents). Unset: the API uses fixtures. */
  readonly orchestratorRuntimeArn?: string;
  /** Web origins allowed by CORS, each https://host[:port] with no path. */
  readonly corsOrigins?: string[];
  /** WAF web ACL (CLOUDFRONT scope, from ApiEdgeStack in us-east-1) for the distribution. */
  readonly webAclArn?: string;
  /** Site photos bucket (NakshaData). Set: upload URLs are presigned S3 PUTs. Unset: the stub. */
  readonly photosBucket?: s3.IBucket;
}

const ORIGIN = /^https:\/\/[a-z0-9.-]+(:[0-9]{1,5})?$/;

/**
 * The API (FastAPI) on ECS Fargate behind CloudFront.
 *
 * - CloudFront gives HTTPS on its own domain and passes WebSockets (/ws); an API Gateway HTTP API
 *   cannot carry WebSocket upgrades.
 * - The load balancer is internal, in subnets with no internet route. It admits only the security
 *   group CloudFront creates for this VPC origin, and answers 403 unless the request carries the
 *   origin header (value generated in Secrets Manager, never in code).
 * - WAF (ApiEdgeStack, us-east-1) rate-limits each client IP in front of everything.
 * - The task runs in a public subnet with a public IP so it can reach AWS APIs without a NAT
 *   gateway; its security group only lets the load balancer in.
 * - Exactly one task: Stage 1 keeps projects and jobs in memory. Deploys stop the old task before
 *   starting the new one (short downtime, never two copies with split state).
 * - The task role may only invoke the orchestrator runtime and sign photo uploads (PutObject under
 *   projects/ in the photos bucket); nothing else.
 */
export class ApiStack extends Stack {
  readonly distribution: cloudfront.Distribution;
  readonly taskRole: iam.Role;
  readonly service: ecs.FargateService;

  constructor(scope: Construct, id: string, props: ApiStackProps) {
    super(scope, id, props);
    for (const o of props.corsOrigins ?? []) {
      if (!ORIGIN.test(o)) throw new Error(`corsOrigins: ${JSON.stringify(o)} is not https://host[:port]`);
    }

    const vpc = new ec2.Vpc(this, "Vpc", {
      maxAzs: 2,
      natGateways: 0,
      subnetConfiguration: [
        { name: "public", subnetType: ec2.SubnetType.PUBLIC, cidrMask: 24 },
        { name: "internal", subnetType: ec2.SubnetType.PRIVATE_ISOLATED, cidrMask: 24 },
      ],
    });

    const albSg = new ec2.SecurityGroup(this, "AlbSg", {
      vpc,
      allowAllOutbound: false,
      description: "Internal API load balancer: HTTP from the CloudFront VPC origin only",
    });

    const taskSg = new ec2.SecurityGroup(this, "TaskSg", {
      vpc,
      allowAllOutbound: false,
      description: "API task: in from the load balancer only, out HTTPS only",
    });
    taskSg.addIngressRule(albSg, ec2.Port.tcp(API_PORT), "load balancer");
    taskSg.addEgressRule(ec2.Peer.anyIpv4(), ec2.Port.tcp(443), "AWS APIs (AgentCore, Cognito keys, ECR, logs)");
    albSg.addEgressRule(taskSg, ec2.Port.tcp(API_PORT), "API task");

    const alb = new elbv2.ApplicationLoadBalancer(this, "Alb", {
      vpc,
      internetFacing: false,
      securityGroup: albSg,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
      dropInvalidHeaderFields: true,
    });

    const originSecret = new secretsmanager.Secret(this, "OriginVerify", {
      description: "Naksha API: header value CloudFront sends and the load balancer requires",
      generateSecretString: { excludePunctuation: true, passwordLength: 48 },
    });
    // A CloudFormation dynamic reference ({{resolve:secretsmanager:...}}), resolved at deploy time.
    const originToken = originSecret.secretValue.unsafeUnwrap();

    const vpcOrigin = new cloudfront.VpcOrigin(this, "AlbOrigin", {
      endpoint: cloudfront.VpcOriginEndpoint.applicationLoadBalancer(alb),
      protocolPolicy: cloudfront.OriginProtocolPolicy.HTTP_ONLY,
      httpPort: 80,
    });

    this.distribution = new cloudfront.Distribution(this, "Cdn", {
      comment: "Naksha API",
      webAclId: props.webAclArn,
      priceClass: cloudfront.PriceClass.PRICE_CLASS_200, // includes India
      defaultBehavior: {
        origin: origins.VpcOrigin.withVpcOrigin(vpcOrigin, {
          customHeaders: { [ORIGIN_HEADER]: originToken },
        }),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
        allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
        cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
        // All viewer headers (incl. Authorization and the WebSocket upgrade headers) except Host.
        originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
      },
    });
    const publicUrl = `https://${this.distribution.distributionDomainName}`;

    // CloudFront creates the VPC origin's security group itself; find it once the origin exists
    // and let only that group reach the load balancer.
    const originSg = new cr.AwsCustomResource(this, "VpcOriginSgLookup", {
      onUpdate: {
        service: "EC2",
        action: "describeSecurityGroups",
        parameters: {
          Filters: [
            { Name: "vpc-id", Values: [vpc.vpcId] },
            { Name: "group-name", Values: [`${VPC_ORIGIN_SG}*`] },
          ],
        },
        // Carries the VPC origin id, so a new origin means a new lookup (never a stale group id).
        physicalResourceId: cr.PhysicalResourceId.of(`vpc-origin-sg-${vpcOrigin.vpcOriginId}`),
        outputPaths: ["SecurityGroups.0.GroupId"],
      },
      policy: cr.AwsCustomResourcePolicy.fromStatements([
        // Describe calls have no resource-level permissions.
        new iam.PolicyStatement({ actions: ["ec2:DescribeSecurityGroups"], resources: ["*"] }),
      ]),
      installLatestAwsSdk: false,
    });
    originSg.node.addDependency(vpcOrigin, this.distribution);
    new ec2.CfnSecurityGroupIngress(this, "AlbFromCloudFront", {
      groupId: albSg.securityGroupId,
      ipProtocol: "tcp",
      fromPort: 80,
      toPort: 80,
      sourceSecurityGroupId: originSg.getResponseField("SecurityGroups.0.GroupId"),
      description: "CloudFront VPC origin",
    });

    this.taskRole = new iam.Role(this, "TaskRole", {
      assumedBy: new iam.ServicePrincipal("ecs-tasks.amazonaws.com", {
        conditions: {
          StringEquals: { "aws:SourceAccount": this.account },
          ArnLike: { "aws:SourceArn": `arn:${this.partition}:ecs:${this.region}:${this.account}:*` },
        },
      }),
      description: "Naksha API task: invoke the orchestrator runtime, sign photo uploads",
    });
    if (props.orchestratorRuntimeArn) {
      this.taskRole.addToPolicy(
        new iam.PolicyStatement({
          actions: ["bedrock-agentcore:InvokeAgentRuntime"],
          // The runtime and its endpoints (DEFAULT); both are checked on each call.
          resources: [props.orchestratorRuntimeArn, `${props.orchestratorRuntimeArn}/*`],
        }),
      );
    }

    if (props.photosBucket) {
      // A presigned URL acts with the signer's rights: PutObject on photo keys and nothing more.
      this.taskRole.addToPolicy(
        new iam.PolicyStatement({
          actions: ["s3:PutObject"],
          resources: [props.photosBucket.arnForObjects("projects/*")],
        }),
      );
    }

    const repoRoot = path.join(__dirname, "..", "..", "..");
    const image = new ecrAssets.DockerImageAsset(this, "ApiImage", {
      directory: repoRoot,
      file: "api/Dockerfile",
      platform: ecrAssets.Platform.LINUX_ARM64,
      // Only the files the Dockerfile copies; never .env, .git, node_modules or tests.
      exclude: ["**", "!pyproject.toml", "!uv.lock", "!api/**", "!agents/**", "!contracts/**", "!fixtures/**", "**/__pycache__/**", "**/tests/**", "**/.env*"],
    });

    const taskDef = new ecs.FargateTaskDefinition(this, "Task", {
      cpu: 256,
      memoryLimitMiB: 512,
      runtimePlatform: {
        cpuArchitecture: ecs.CpuArchitecture.ARM64,
        operatingSystemFamily: ecs.OperatingSystemFamily.LINUX,
      },
      taskRole: this.taskRole,
    });
    const environment: Record<string, string> = {
      NAKSHA_ENV: "prod",
      AWS_REGION: this.region,
      COGNITO_USER_POOL_ID: props.userPoolId,
      COGNITO_CLIENT_ID: props.userPoolClientId,
      NAKSHA_PUBLIC_BASE_URL: publicUrl,
      NAKSHA_CORS_ORIGINS: (props.corsOrigins ?? []).join(","),
    };
    if (props.orchestratorRuntimeArn) environment.ORCHESTRATOR_RUNTIME_ARN = props.orchestratorRuntimeArn;
    if (props.photosBucket) environment.NAKSHA_PHOTOS_BUCKET = props.photosBucket.bucketName;
    taskDef.addContainer("api", {
      image: ecs.ContainerImage.fromDockerImageAsset(image),
      portMappings: [{ containerPort: API_PORT }],
      environment,
      logging: ecs.LogDrivers.awsLogs({
        streamPrefix: "api",
        logGroup: new logs.LogGroup(this, "Logs", {
          retention: logs.RetentionDays.ONE_MONTH,
          removalPolicy: RemovalPolicy.RETAIN,
        }),
      }),
    });

    const cluster = new ecs.Cluster(this, "Cluster", { vpc });
    this.service = new ecs.FargateService(this, "Service", {
      cluster,
      taskDefinition: taskDef,
      desiredCount: 1,
      minHealthyPercent: 0,
      maxHealthyPercent: 100,
      assignPublicIp: true,
      vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
      securityGroups: [taskSg],
      circuitBreaker: { rollback: true },
    });

    const listener = alb.addListener("Http", {
      port: 80,
      open: false,
      defaultAction: elbv2.ListenerAction.fixedResponse(403, { contentType: "text/plain", messageBody: "forbidden" }),
    });
    listener.addTargets("Api", {
      priority: 1,
      conditions: [elbv2.ListenerCondition.httpHeader(ORIGIN_HEADER, [originToken])],
      port: API_PORT,
      protocol: elbv2.ApplicationProtocol.HTTP,
      targets: [this.service],
      healthCheck: { path: "/health", healthyHttpCodes: "200" },
      deregistrationDelay: Duration.seconds(10),
    });

    Tags.of(this).add("project", "naksha");
    new CfnOutput(this, "ApiUrl", { value: publicUrl });
  }
}
