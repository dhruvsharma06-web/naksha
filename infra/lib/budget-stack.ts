import { Stack, StackProps, Tags } from "aws-cdk-lib";
import * as budgets from "aws-cdk-lib/aws-budgets";
import { Construct } from "constructs";

export interface BudgetStackProps extends StackProps {
  monthlyBudgetUsd: number;
  budgetEmail: string;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export class BudgetStack extends Stack {
  constructor(scope: Construct, id: string, props: BudgetStackProps) {
    super(scope, id, props);
    const { monthlyBudgetUsd, budgetEmail } = props;

    if (typeof monthlyBudgetUsd !== "number" || !Number.isFinite(monthlyBudgetUsd) || monthlyBudgetUsd <= 0) {
      throw new Error("Context 'monthlyBudgetUsd' is required and must be a number > 0 (e.g. -c monthlyBudgetUsd=100)");
    }
    if (typeof budgetEmail !== "string" || !EMAIL_RE.test(budgetEmail)) {
      throw new Error("Context 'budgetEmail' is required and must be a valid email (e.g. -c budgetEmail=you@example.com)");
    }

    const notification = (type: "ACTUAL" | "FORECASTED", threshold: number) => ({
      notification: {
        notificationType: type,
        comparisonOperator: "GREATER_THAN",
        threshold,
        thresholdType: "PERCENTAGE",
      },
      subscribers: [{ subscriptionType: "EMAIL", address: budgetEmail }],
    });

    new budgets.CfnBudget(this, "MonthlyCostBudget", {
      budget: {
        budgetType: "COST",
        timeUnit: "MONTHLY",
        budgetLimit: { amount: monthlyBudgetUsd, unit: "USD" },
      },
      notificationsWithSubscribers: [
        notification("ACTUAL", 50),
        notification("ACTUAL", 80),
        notification("ACTUAL", 100),
        notification("FORECASTED", 100),
      ],
    });

    Tags.of(this).add("project", "naksha");
  }
}
