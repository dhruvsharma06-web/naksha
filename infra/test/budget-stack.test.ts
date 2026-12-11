import { test } from "node:test";
import assert from "node:assert/strict";
import { App } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";
import { BudgetStack } from "../lib/budget-stack";

function build(monthlyBudgetUsd: number, budgetEmail: string) {
  const app = new App();
  return Template.fromStack(new BudgetStack(app, "NakshaBudget", { monthlyBudgetUsd, budgetEmail }));
}

test("budget type, time unit and limit", () => {
  const t = build(150, "a@example.com");
  t.resourceCountIs("AWS::Budgets::Budget", 1);
  t.hasResourceProperties("AWS::Budgets::Budget", {
    Budget: { BudgetType: "COST", TimeUnit: "MONTHLY", BudgetLimit: { Amount: 150, Unit: "USD" } },
  });
});

test("notifications: ACTUAL 50/80/100 and FORECASTED 100 to email", () => {
  const t = build(100, "a@example.com");
  const [res] = Object.values(t.findResources("AWS::Budgets::Budget")) as any[];
  const ns = res.Properties.NotificationsWithSubscribers;
  assert.equal(ns.length, 4);
  const got = ns.map((n: any) => `${n.Notification.NotificationType}:${n.Notification.Threshold}`).sort();
  assert.deepEqual(got, ["ACTUAL:100", "ACTUAL:50", "ACTUAL:80", "FORECASTED:100"]);
  for (const n of ns) {
    assert.equal(n.Notification.ComparisonOperator, "GREATER_THAN");
    assert.equal(n.Notification.ThresholdType, "PERCENTAGE");
    assert.deepEqual(n.Subscribers, [{ SubscriptionType: "EMAIL", Address: "a@example.com" }]);
  }
});

test("invalid amount throws", () => {
  for (const v of [0, -5, NaN]) assert.throws(() => build(v, "a@example.com"), /monthlyBudgetUsd/);
});

test("invalid email throws", () => {
  for (const e of ["", "nope", undefined as unknown as string]) assert.throws(() => build(10, e), /budgetEmail/);
});
