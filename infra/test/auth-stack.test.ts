import { test } from "node:test";
import assert from "node:assert/strict";
import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import * as path from "node:path";
import { AuthStack, AuthStackProps, SMS_SENDING_CALLS } from "../lib/auth-stack";

// The real handler file the stack deploys (tests run from dist/test).
// eslint-disable-next-line @typescript-eslint/no-require-imports
const preSignUp = require(path.join(__dirname, "..", "..", "lambda", "pre-signup", "index.js"));

function build(props: AuthStackProps = {}) {
  const app = new App();
  return Template.fromStack(new AuthStack(app, "NakshaAuth", { env: { region: "ap-south-1" }, ...props }));
}

function signUpEvent(phone: unknown, triggerSource = "PreSignUp_SignUp") {
  return { triggerSource, request: { userAttributes: { phone_number: phone } }, response: {} };
}

test("one user pool: phone sign-in with SMS one-time codes", () => {
  const t = build();
  t.resourceCountIs("AWS::Cognito::UserPool", 1);
  t.hasResourceProperties("AWS::Cognito::UserPool", {
    UserPoolName: "naksha-users",
    UserPoolTier: "ESSENTIALS",
    UsernameAttributes: ["phone_number"],
    AutoVerifiedAttributes: ["phone_number"],
    MfaConfiguration: "OFF",
    DeletionProtection: "ACTIVE",
    Policies: Match.objectLike({
      SignInPolicy: { AllowedFirstAuthFactors: Match.arrayWith(["PASSWORD", "SMS_OTP"]) },
      PasswordPolicy: Match.objectLike({ MinimumLength: 12 }),
    }),
    AccountRecoverySetting: {
      RecoveryMechanisms: [{ Name: "verified_phone_number", Priority: 1 }],
    },
    SmsConfiguration: Match.objectLike({ SnsRegion: "ap-south-1" }),
  });
});

test("user pool is kept if the stack is deleted", () => {
  const t = build();
  t.hasResource("AWS::Cognito::UserPool", { DeletionPolicy: "Retain", UpdateReplacePolicy: "Retain" });
});

test("web client: public, USER_AUTH, no user-existence leaks, short-lived tokens", () => {
  const t = build();
  t.resourceCountIs("AWS::Cognito::UserPoolClient", 1);
  t.hasResourceProperties("AWS::Cognito::UserPoolClient", {
    ClientName: "naksha-web",
    GenerateSecret: false,
    PreventUserExistenceErrors: "ENABLED",
    EnableTokenRevocation: true,
    IdTokenValidity: 60,
    AccessTokenValidity: 60,
    RefreshTokenValidity: 43200,
    WriteAttributes: ["phone_number"],
  });
  const [client] = Object.values(t.findResources("AWS::Cognito::UserPoolClient")) as any[];
  const flows: string[] = client.Properties.ExplicitAuthFlows;
  assert.ok(flows.includes("ALLOW_USER_AUTH"));
  assert.ok(flows.includes("ALLOW_REFRESH_TOKEN_AUTH"));
  for (const weak of ["ALLOW_USER_PASSWORD_AUTH", "ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_CUSTOM_AUTH"]) {
    assert.ok(!flows.includes(weak), `${weak} must be off`);
  }
});

test("SMS role can only be assumed by Cognito for this pool", () => {
  const t = build();
  const roles = (Object.values(t.findResources("AWS::IAM::Role")) as any[]).filter(
    (r) => r.Properties.AssumeRolePolicyDocument.Statement[0].Principal.Service === "cognito-idp.amazonaws.com",
  );
  assert.equal(roles.length, 1);
  const stmt = roles[0].Properties.AssumeRolePolicyDocument.Statement[0];
  assert.ok(stmt.Condition?.StringEquals?.["sts:ExternalId"], "external id condition expected");
});

test("pre sign-up trigger is wired to the pool and Cognito may invoke it", () => {
  const t = build();
  const [pool] = Object.values(t.findResources("AWS::Cognito::UserPool")) as any[];
  const fnRef = pool.Properties.LambdaConfig?.PreSignUp?.["Fn::GetAtt"]?.[0];
  assert.ok(fnRef, "PreSignUp trigger expected");
  const fn = t.findResources("AWS::Lambda::Function")[fnRef];
  assert.equal(fn.Properties.Runtime, "nodejs22.x");
  t.hasResourceProperties("AWS::Lambda::Permission", {
    Action: "lambda:InvokeFunction",
    Principal: "cognito-idp.amazonaws.com",
    FunctionName: { "Fn::GetAtt": [fnRef, "Arn"] },
  });
});

test("pre sign-up allows Indian mobile numbers", async () => {
  for (const phone of ["+919876543210", "+916000000000", "+917999999999", "+918123456789"]) {
    const event = signUpEvent(phone);
    assert.equal(await preSignUp.handler(event), event, phone);
  }
  const admin = signUpEvent("+919876543210", "PreSignUp_AdminCreateUser");
  assert.equal(await preSignUp.handler(admin), admin);
});

test("pre sign-up refuses every other number and odd events", async () => {
  const bad = [
    "+14155550100", // US
    "+447700900123", // UK
    "+881234567890", // satellite, premium rate
    "+915876543210", // Indian, not a mobile range
    "+91987654321", // too short
    "+9198765432100", // too long
    "+91 9876543210",
    "919876543210",
    "+919876543210\n", // trailing newline
    "+९१९८७६५४३२१०", // Devanagari digits
    "",
    undefined,
    null,
    9198765432100,
  ];
  for (const phone of bad) {
    await assert.rejects(preSignUp.handler(signUpEvent(phone)), /Indian mobile numbers/, String(phone));
  }
  await assert.rejects(preSignUp.handler(signUpEvent("+919876543210", "PreSignUp_ExternalProvider")));
  await assert.rejects(preSignUp.handler({}));
  await assert.rejects(preSignUp.handler(undefined));
});

test("WAF limits each IP, tighter on SMS-sending calls, and guards the pool", () => {
  const t = build();
  t.resourceCountIs("AWS::WAFv2::WebACL", 1);
  const [acl] = Object.values(t.findResources("AWS::WAFv2::WebACL")) as any[];
  assert.equal(acl.Properties.Scope, "REGIONAL");
  const [sms, all] = acl.Properties.Rules;
  assert.deepEqual(sms.Action, { Block: {} });
  assert.equal(sms.Statement.RateBasedStatement.Limit, 50);
  assert.equal(sms.Statement.RateBasedStatement.AggregateKeyType, "IP");
  const matched = sms.Statement.RateBasedStatement.ScopeDownStatement.OrStatement.Statements.map(
    (st: any) => st.ByteMatchStatement.SearchString,
  );
  assert.deepEqual(
    matched,
    SMS_SENDING_CALLS.map((c) => `awscognitoidentityproviderservice.${c.toLowerCase()}`),
  );
  assert.ok(SMS_SENDING_CALLS.includes("SignUp") && SMS_SENDING_CALLS.includes("InitiateAuth"));
  assert.deepEqual(all.Action, { Block: {} });
  assert.equal(all.Statement.RateBasedStatement.Limit, 500);
  assert.equal(all.Statement.RateBasedStatement.ScopeDownStatement, undefined);
  const [poolId] = Object.keys(t.findResources("AWS::Cognito::UserPool"));
  t.hasResourceProperties("AWS::WAFv2::WebACLAssociation", {
    ResourceArn: { "Fn::GetAtt": [poolId, "Arn"] },
  });
});

test("SNS SMS spend cap and Transactional type are set; role may only set them", () => {
  const t = build({ smsMonthlySpendLimitUsd: 5 });
  const [res] = Object.values(t.findResources("Custom::AWS")) as any[];
  for (const key of ["Create", "Update"]) {
    const call = JSON.parse(res.Properties[key]);
    assert.equal(call.action, "SetSMSAttributes");
    assert.deepEqual(call.parameters.attributes, { MonthlySpendLimit: "5", DefaultSMSType: "Transactional" });
  }
  assert.equal(res.Properties.Delete, undefined, "account settings are left in place on delete");
  const policies = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  const statements = policies.flatMap((p) => p.Properties.PolicyDocument.Statement);
  assert.deepEqual(statements, [{ Action: "sns:SetSMSAttributes", Effect: "Allow", Resource: "*" }]);
});

test("SMS spend cap defaults to the AWS starting quota of 1 USD", () => {
  const [res] = Object.values(build().findResources("Custom::AWS")) as any[];
  assert.equal(JSON.parse(res.Properties.Create).parameters.attributes.MonthlySpendLimit, "1");
});

test("bad guard settings are refused at synth time", () => {
  for (const props of [
    { smsMonthlySpendLimitUsd: 0 },
    { smsMonthlySpendLimitUsd: 2.5 },
    { smsCallsPer5MinPerIp: 5 },
    { allCallsPer5MinPerIp: 0 },
  ]) {
    assert.throws(() => build(props), /must be/, JSON.stringify(props));
  }
});

test("outputs the ids the API needs", () => {
  const t = build();
  t.hasOutput("UserPoolId", {});
  t.hasOutput("UserPoolClientId", {});
});
