import * as path from "node:path";
import { CfnOutput, Duration, RemovalPolicy, Stack, StackProps, Tags } from "aws-cdk-lib";
import * as cognito from "aws-cdk-lib/aws-cognito";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as cr from "aws-cdk-lib/custom-resources";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import { Construct } from "constructs";

/** Cognito API calls that can make Cognito send an SMS. */
export const SMS_SENDING_CALLS = [
  "SignUp",
  "ResendConfirmationCode",
  "InitiateAuth",
  "RespondToAuthChallenge",
  "ForgotPassword",
  "UpdateUserAttributes",
  "GetUserAttributeVerificationCode",
];

export interface AuthStackProps extends StackProps {
  /**
   * Account-wide SNS monthly SMS spend cap in USD for this region. AWS starts every account
   * at 1; a higher value needs an AWS support case first, or the deploy fails.
   */
  readonly smsMonthlySpendLimitUsd?: number;
  /** Per-IP limit on SMS-sending Cognito calls in any 5 minutes. */
  readonly smsCallsPer5MinPerIp?: number;
  /** Per-IP limit on all Cognito calls in any 5 minutes. */
  readonly allCallsPer5MinPerIp?: number;
}

/**
 * S1.3 sign-in: a Cognito user pool where home owners sign in with their phone number and a
 * one-time SMS code (USER_AUTH flow, SMS_OTP first factor).
 *
 * Cognito requires password to stay allowed as a first factor; the web app only offers the
 * SMS code. The API accepts ID tokens from the "naksha-web" client only (see api/auth.py).
 *
 * Guards against SMS pumping: sign-up for +91 mobile numbers only, WAF rate limits per IP,
 * and the SNS monthly SMS spend cap.
 *
 * Before real users: SMS to Indian numbers needs DLT sender/template registration and the
 * account must leave the SNS SMS sandbox (see docs/decisions.md).
 */
export class AuthStack extends Stack {
  readonly userPool: cognito.UserPool;
  readonly webClient: cognito.UserPoolClient;

  constructor(scope: Construct, id: string, props: AuthStackProps = {}) {
    super(scope, id, props);
    const spendLimit = props.smsMonthlySpendLimitUsd ?? 1;
    const smsLimit = props.smsCallsPer5MinPerIp ?? 50;
    const allLimit = props.allCallsPer5MinPerIp ?? 500;
    if (!Number.isInteger(spendLimit) || spendLimit < 1) throw new Error("smsMonthlySpendLimitUsd must be a whole number >= 1");
    for (const n of [smsLimit, allLimit]) {
      if (!Number.isInteger(n) || n < 10) throw new Error("WAF rate limits must be whole numbers >= 10");
    }

    // Guard 1: only Indian mobile numbers may sign up (lambda/pre-signup/index.js).
    const preSignUp = new lambda.Function(this, "PreSignUp", {
      runtime: lambda.Runtime.NODEJS_22_X,
      handler: "index.handler",
      code: lambda.Code.fromAsset(path.join(__dirname, "..", "..", "lambda", "pre-signup")),
      memorySize: 128,
      timeout: Duration.seconds(3),
      description: "Naksha: allow sign-up for +91 mobile numbers only",
      logGroup: new logs.LogGroup(this, "PreSignUpLogs", {
        retention: logs.RetentionDays.ONE_MONTH,
        removalPolicy: RemovalPolicy.DESTROY,
      }),
    });

    this.userPool = new cognito.UserPool(this, "Users", {
      userPoolName: "naksha-users",
      featurePlan: cognito.FeaturePlan.ESSENTIALS,
      selfSignUpEnabled: true,
      signInAliases: { phone: true },
      autoVerify: { phone: true },
      standardAttributes: { phoneNumber: { required: true, mutable: true } },
      signInPolicy: { allowedFirstAuthFactors: { password: true, smsOtp: true } },
      passwordPolicy: {
        minLength: 12,
        requireLowercase: true,
        requireUppercase: true,
        requireDigits: true,
        requireSymbols: true,
        tempPasswordValidity: Duration.days(1),
      },
      mfa: cognito.Mfa.OFF,
      accountRecovery: cognito.AccountRecovery.PHONE_ONLY_WITHOUT_MFA,
      userVerification: { smsMessage: "Your Naksha verification code is {####}" },
      snsRegion: this.region,
      deletionProtection: true,
      removalPolicy: RemovalPolicy.RETAIN,
      lambdaTriggers: { preSignUp },
    });

    this.webClient = this.userPool.addClient("Web", {
      userPoolClientName: "naksha-web",
      generateSecret: false, // a browser app cannot keep a secret
      authFlows: { user: true, userSrp: true },
      preventUserExistenceErrors: true,
      enableTokenRevocation: true,
      idTokenValidity: Duration.hours(1),
      accessTokenValidity: Duration.hours(1),
      refreshTokenValidity: Duration.days(30),
      readAttributes: new cognito.ClientAttributes().withStandardAttributes({
        phoneNumber: true,
        phoneNumberVerified: true,
      }),
      writeAttributes: new cognito.ClientAttributes().withStandardAttributes({ phoneNumber: true }),
    });

    // Guard 2: WAF rate limits per IP, tighter on the calls that send an SMS.
    const smsCallMatch: wafv2.CfnWebACL.StatementProperty[] = SMS_SENDING_CALLS.map((call) => ({
      byteMatchStatement: {
        fieldToMatch: { singleHeader: { Name: "x-amz-target" } },
        positionalConstraint: "EXACTLY",
        searchString: `awscognitoidentityproviderservice.${call.toLowerCase()}`,
        textTransformations: [{ priority: 0, type: "LOWERCASE" }],
      },
    }));
    const visibility = (name: string) => ({
      cloudWatchMetricsEnabled: true,
      metricName: name,
      sampledRequestsEnabled: true,
    });
    const acl = new wafv2.CfnWebACL(this, "UserPoolAcl", {
      name: "naksha-user-pool",
      scope: "REGIONAL",
      defaultAction: { allow: {} },
      visibilityConfig: visibility("naksha-user-pool"),
      rules: [
        {
          name: "sms-calls-per-ip",
          priority: 0,
          action: { block: {} },
          statement: {
            rateBasedStatement: {
              aggregateKeyType: "IP",
              evaluationWindowSec: 300,
              limit: smsLimit,
              scopeDownStatement: { orStatement: { statements: smsCallMatch } },
            },
          },
          visibilityConfig: visibility("naksha-sms-calls-per-ip"),
        },
        {
          name: "all-calls-per-ip",
          priority: 1,
          action: { block: {} },
          statement: {
            rateBasedStatement: { aggregateKeyType: "IP", evaluationWindowSec: 300, limit: allLimit },
          },
          visibilityConfig: visibility("naksha-all-calls-per-ip"),
        },
      ],
    });
    new wafv2.CfnWebACLAssociation(this, "UserPoolAclAssociation", {
      resourceArn: this.userPool.userPoolArn,
      webAclArn: acl.attrArn,
    });

    // Guard 3: cap the account's SMS spend and send codes as Transactional messages.
    // These SNS settings are account-wide for this region; leaving them on stack delete is deliberate.
    new cr.AwsCustomResource(this, "SmsSettings", {
      onUpdate: {
        service: "SNS",
        action: "SetSMSAttributes",
        parameters: {
          attributes: { MonthlySpendLimit: String(spendLimit), DefaultSMSType: "Transactional" },
        },
        physicalResourceId: cr.PhysicalResourceId.of("naksha-sns-sms-settings"),
      },
      policy: cr.AwsCustomResourcePolicy.fromStatements([
        // SetSMSAttributes has no resource-level permissions.
        new iam.PolicyStatement({ actions: ["sns:SetSMSAttributes"], resources: ["*"] }),
      ]),
      installLatestAwsSdk: false,
    });

    Tags.of(this).add("project", "naksha");

    // Values for the API's COGNITO_USER_POOL_ID and COGNITO_CLIENT_ID (not secrets).
    new CfnOutput(this, "UserPoolId", { value: this.userPool.userPoolId });
    new CfnOutput(this, "UserPoolClientId", { value: this.webClient.userPoolClientId });
  }
}
