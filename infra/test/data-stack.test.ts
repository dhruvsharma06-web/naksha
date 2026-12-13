import { test } from "node:test";
import assert from "node:assert/strict";
import * as path from "node:path";
import { App } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";
import { DataStack, DataStackProps, PHOTO_PREFIX } from "../lib/data-stack";

// The real handler file the stack deploys (tests run from dist/test).
// eslint-disable-next-line @typescript-eslint/no-require-imports
const guard = require(path.join(__dirname, "..", "..", "lambda", "photo-guard", "index.js"));

const ENV = { region: "ap-south-1", account: "111111111111" };

function make(props: DataStackProps = { corsOrigins: ["https://app.example.com"] }) {
  const app = new App();
  return Template.fromStack(new DataStack(app, "NakshaData", { env: ENV, ...props }));
}

const only = (t: Template, type: string): any => {
  const all = Object.values(t.findResources(type)) as any[];
  assert.equal(all.length, 1, `exactly one ${type}`);
  return all[0];
};

test("photos bucket: private, owner-enforced, encrypted, kept on stack deletion", () => {
  const bucket = only(make(), "AWS::S3::Bucket");
  assert.equal(bucket.DeletionPolicy, "Retain");
  const p = bucket.Properties;
  assert.deepEqual(p.PublicAccessBlockConfiguration, {
    BlockPublicAcls: true,
    BlockPublicPolicy: true,
    IgnorePublicAcls: true,
    RestrictPublicBuckets: true,
  });
  assert.deepEqual(p.OwnershipControls, { Rules: [{ ObjectOwnership: "BucketOwnerEnforced" }] });
  assert.equal(p.BucketEncryption.ServerSideEncryptionConfiguration[0].ServerSideEncryptionByDefault.SSEAlgorithm, "AES256");
  assert.equal(p.VersioningConfiguration, undefined);
  assert.equal(p.BucketName, undefined, "generated name, never a guessable fixed one");
  const rules = p.LifecycleConfiguration.Rules;
  assert.equal(rules.length, 1);
  assert.deepEqual(rules[0].AbortIncompleteMultipartUpload, { DaysAfterInitiation: 1 });
  assert.equal(rules[0].ExpirationInDays, undefined, "photos are the site record: never expired");
});

test("photos bucket policy: HTTPS and TLS 1.2+ only, and nothing that grants access", () => {
  const doc = only(make(), "AWS::S3::BucketPolicy").Properties.PolicyDocument;
  assert.ok(doc.Statement.length >= 1);
  for (const s of doc.Statement) assert.equal(s.Effect, "Deny", JSON.stringify(s));
  const text = JSON.stringify(doc.Statement);
  assert.ok(text.includes('"aws:SecureTransport":"false"'));
  assert.ok(text.includes('"s3:TlsVersion":1.2'));
});

test("CORS: PUT only, from the configured web origins only; none when none are given", () => {
  const cors = only(make(), "AWS::S3::Bucket").Properties.CorsConfiguration;
  assert.deepEqual(cors.CorsRules, [
    { AllowedHeaders: ["content-type"], AllowedMethods: ["PUT"], AllowedOrigins: ["https://app.example.com"], MaxAge: 3000 },
  ]);
  assert.equal(only(make({}), "AWS::S3::Bucket").Properties.CorsConfiguration, undefined);
  for (const bad of ["*", "http://app.example.com", "https://a.com/", ""]) {
    assert.throws(() => make({ corsOrigins: [bad] }), /corsOrigins/, bad);
  }
});

test("photo guard: runs on every new object under projects/ and may only delete there", () => {
  const t = make();
  const fns = Object.values(t.findResources("AWS::Lambda::Function")) as any[];
  const fn = fns.find((f) => f.Properties.Description?.startsWith("Deletes site photos")).Properties;
  assert.equal(fn.Runtime, "nodejs22.x");
  assert.deepEqual(fn.Architectures, ["arm64"]);
  const notes = only(t, "Custom::S3BucketNotifications").Properties.NotificationConfiguration;
  assert.equal(notes.LambdaFunctionConfigurations.length, 1);
  const n = notes.LambdaFunctionConfigurations[0];
  assert.equal(n.Events[0], "s3:ObjectCreated:*");
  assert.deepEqual(n.Filter.Key.FilterRules, [{ Name: "prefix", Value: PHOTO_PREFIX }]);

  const policies = Object.values(t.findResources("AWS::IAM::Policy")) as any[];
  const mine = policies.filter((p) => JSON.stringify(p.Properties.Roles).includes("PhotoGuard"));
  assert.equal(mine.length, 1);
  const stmts = mine[0].Properties.PolicyDocument.Statement;
  const s3Stmts = stmts.filter((s: any) => JSON.stringify(s.Action).includes("s3:"));
  assert.equal(s3Stmts.length, 1);
  assert.equal(s3Stmts[0].Action, "s3:DeleteObject");
  assert.ok(JSON.stringify(s3Stmts[0].Resource).endsWith('"/projects/*"]]}'), JSON.stringify(s3Stmts[0].Resource));
  // Everything else is sending failed events to its own queue.
  for (const s of stmts.filter((x: any) => x !== s3Stmts[0])) {
    for (const a of [s.Action].flat()) assert.match(a, /^sqs:(SendMessage|GetQueueAttributes|GetQueueUrl)$/);
    assert.ok(JSON.stringify(s.Resource).includes("PhotoGuardFailures"));
  }
});

test("guard failures: two retries, then a 14-day encrypted queue", () => {
  const t = make();
  const cfg = only(t, "AWS::Lambda::EventInvokeConfig").Properties;
  assert.equal(cfg.MaximumRetryAttempts, 2);
  assert.ok(JSON.stringify(cfg.DestinationConfig.OnFailure).includes("PhotoGuardFailures"));
  const q = only(t, "AWS::SQS::Queue").Properties;
  assert.equal(q.MessageRetentionPeriod, 14 * 24 * 3600);
  assert.equal(q.SqsManagedSseEnabled, true);
});

function event(key: string, size: unknown, eventName = "ObjectCreated:Put") {
  return { Records: [{ eventName, s3: { bucket: { name: "b" }, object: { key, size } } }] };
}

async function run(ev: unknown) {
  const deleted: string[][] = [];
  const result = await guard.makeHandler(async (b: string, k: string) => {
    deleted.push([b, k]);
  })(ev);
  return { deleted, result };
}

test("guard deletes photos over 10 MB and keeps the rest", async () => {
  assert.equal(guard.MAX_PHOTO_BYTES, 10 * 1024 * 1024); // api/routes.py MAX_PHOTO_BYTES
  const key = "projects/prj_1/photos/pho_1";
  assert.deepEqual((await run(event(key, guard.MAX_PHOTO_BYTES))).deleted, []);
  assert.deepEqual((await run(event(key, 0))).deleted, []);
  const big = await run(event(key, guard.MAX_PHOTO_BYTES + 1));
  assert.deepEqual(big.deleted, [["b", key]]);
  assert.deepEqual(big.result, { deleted: 1 });
});

test("guard deletes uploads whose size it cannot read; decodes event keys", async () => {
  for (const size of [undefined, null, "5", -1, NaN, Infinity]) {
    assert.equal((await run(event("projects/x", size))).deleted.length, 1, String(size));
  }
  const spaced = await run(event("projects/a+b/%C3%A9", 20 * 1024 * 1024));
  assert.deepEqual(spaced.deleted, [["b", "projects/a b/é"]]);
});

test("guard tries every delete, then fails the event if any failed or a key was unreadable", async () => {
  const tried: string[] = [];
  const handler = guard.makeHandler(async (_b: string, k: string) => {
    tried.push(k);
    if (k === "projects/bad") throw Object.assign(new Error("denied"), { name: "AccessDenied" });
  });
  const big = guard.MAX_PHOTO_BYTES + 1;
  const ev = {
    Records: [event("projects/bad", big).Records[0], event("projects/good", big).Records[0]],
  };
  await assert.rejects(handler(ev), /1 delete\(s\) failed, 0 unreadable/);
  assert.deepEqual(tried.sort(), ["projects/bad", "projects/good"]);

  const broken = { Records: [event("projects/%E0%A4%A", big).Records[0], event("projects/ok", big).Records[0]] };
  const done: string[] = [];
  await assert.rejects(
    guard.makeHandler(async (_b: string, k: string) => void done.push(k))(broken),
    /0 delete\(s\) failed, 1 unreadable/,
  );
  assert.deepEqual(done, ["projects/ok"], "a broken key does not stop the other deletes");
});

test("guard ignores other prefixes, other events and malformed records", async () => {
  assert.deepEqual((await run(event("other/x", 1e9))).deleted, []);
  assert.deepEqual((await run(event("projects/x", 1e9, "ObjectRemoved:Delete"))).deleted, []);
  for (const ev of [undefined, {}, { Records: [null, {}, { s3: {} }] }]) {
    assert.deepEqual((await run(ev)).deleted, []);
  }
});
