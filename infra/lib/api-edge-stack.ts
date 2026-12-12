import { CfnOutput, Stack, StackProps, Tags } from "aws-cdk-lib";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import { Construct } from "constructs";

export interface ApiEdgeStackProps extends StackProps {
  /** Requests allowed per client IP per 5 minutes before WAF blocks it. */
  readonly requestsPer5MinPerIp?: number;
}

const visibility = (name: string) => ({
  cloudWatchMetricsEnabled: true,
  metricName: name,
  sampledRequestsEnabled: true,
});

/**
 * WAF for the API's CloudFront distribution. CloudFront web ACLs must live in us-east-1, so this
 * stack is deployed there and the API stack references the ACL across regions.
 * Rules: a per-IP rate limit, AWS common rules (body-size rule only counted, so 6000-char briefs
 * and the Stage 1 stub photo upload are not blocked), and known bad inputs.
 */
export class ApiEdgeStack extends Stack {
  readonly webAcl: wafv2.CfnWebACL;

  constructor(scope: Construct, id: string, props: ApiEdgeStackProps = {}) {
    super(scope, id, props);
    if (this.region !== "us-east-1") throw new Error("ApiEdgeStack must be deployed in us-east-1 (CloudFront WAF)");
    const limit = props.requestsPer5MinPerIp ?? 1000;
    if (!Number.isInteger(limit) || limit < 10 || limit > 100000) {
      throw new Error("requestsPer5MinPerIp must be an integer from 10 to 100000");
    }

    this.webAcl = new wafv2.CfnWebACL(this, "ApiAcl", {
      scope: "CLOUDFRONT",
      defaultAction: { allow: {} },
      visibilityConfig: visibility("naksha-api"),
      rules: [
        {
          name: "rate-per-ip",
          priority: 0,
          action: { block: {} },
          statement: { rateBasedStatement: { limit, aggregateKeyType: "IP" } },
          visibilityConfig: visibility("naksha-api-rate"),
        },
        {
          name: "aws-common",
          priority: 1,
          overrideAction: { none: {} },
          statement: {
            managedRuleGroupStatement: {
              vendorName: "AWS",
              name: "AWSManagedRulesCommonRuleSet",
              ruleActionOverrides: [{ name: "SizeRestrictions_BODY", actionToUse: { count: {} } }],
            },
          },
          visibilityConfig: visibility("naksha-api-common"),
        },
        {
          name: "aws-known-bad-inputs",
          priority: 2,
          overrideAction: { none: {} },
          statement: {
            managedRuleGroupStatement: { vendorName: "AWS", name: "AWSManagedRulesKnownBadInputsRuleSet" },
          },
          visibilityConfig: visibility("naksha-api-bad-inputs"),
        },
      ],
    });

    Tags.of(this).add("project", "naksha");
    new CfnOutput(this, "ApiWebAclArn", { value: this.webAcl.attrArn });
  }
}
