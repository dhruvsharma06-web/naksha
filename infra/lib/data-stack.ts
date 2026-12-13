import * as path from "node:path";
import { CfnOutput, Duration, RemovalPolicy, Stack, StackProps, Tags } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as s3n from "aws-cdk-lib/aws-s3-notifications";
import * as sqs from "aws-cdk-lib/aws-sqs";
import * as lambdaDest from "aws-cdk-lib/aws-lambda-destinations";
import { Construct } from "constructs";

/** Every photo is stored under this prefix: projects/<project_id>/photos/<photo_id>. */
export const PHOTO_PREFIX = "projects/";

export interface DataStackProps extends StackProps {
  /** Web origins allowed to PUT photos from the browser, each https://host[:port]. */
  readonly corsOrigins?: string[];
}

const ORIGIN = /^https:\/\/[a-z0-9.-]+(:[0-9]{1,5})?$/;

/**
 * Stored data that must outlive the API stack: today the site photos bucket.
 *
 * - Private: all public access blocked, objects owned by the bucket, HTTPS (TLS 1.2+) only,
 *   encrypted with S3-managed keys. Photos are reached only through presigned URLs the API signs.
 * - Kept when the stack is deleted (site photos are the project's record).
 * - A presigned PUT cannot cap the upload size, so a small function deletes any photo over
 *   10 MB as soon as it lands (lambda/photo-guard). Events it could not finish (after two
 *   retries) land in a failure queue kept for 14 days, so no oversized photo goes unnoticed.
 */
export class DataStack extends Stack {
  readonly photosBucket: s3.Bucket;
  readonly guardFailures: sqs.Queue;

  constructor(scope: Construct, id: string, props: DataStackProps = {}) {
    super(scope, id, props);
    const corsOrigins = props.corsOrigins ?? [];
    for (const o of corsOrigins) {
      if (!ORIGIN.test(o)) throw new Error(`corsOrigins: ${JSON.stringify(o)} is not https://host[:port]`);
    }

    this.photosBucket = new s3.Bucket(this, "Photos", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      minimumTLSVersion: 1.2,
      versioned: false,
      removalPolicy: RemovalPolicy.RETAIN,
      lifecycleRules: [{ id: "abort-incomplete-uploads", abortIncompleteMultipartUploadAfter: Duration.days(1) }],
      // Browsers upload with a PUT to the presigned URL; nothing else crosses origins.
      cors: corsOrigins.length
        ? [
            {
              allowedMethods: [s3.HttpMethods.PUT],
              allowedOrigins: corsOrigins,
              allowedHeaders: ["content-type"],
              maxAge: 3000,
            },
          ]
        : undefined,
    });

    this.guardFailures = new sqs.Queue(this, "PhotoGuardFailures", {
      encryption: sqs.QueueEncryption.SQS_MANAGED,
      enforceSSL: true,
      retentionPeriod: Duration.days(14),
    });

    const guard = new lambda.Function(this, "PhotoGuard", {
      runtime: lambda.Runtime.NODEJS_22_X,
      architecture: lambda.Architecture.ARM_64,
      handler: "index.handler",
      code: lambda.Code.fromAsset(path.join(__dirname, "..", "..", "lambda", "photo-guard")),
      memorySize: 128,
      timeout: Duration.seconds(10),
      description: "Deletes site photos over 10 MB (presigned PUTs cannot cap the size)",
      retryAttempts: 2,
      onFailure: new lambdaDest.SqsDestination(this.guardFailures),
      logGroup: new logs.LogGroup(this, "PhotoGuardLogs", {
        retention: logs.RetentionDays.ONE_MONTH,
        removalPolicy: RemovalPolicy.DESTROY,
      }),
    });
    // Delete only, only photos: no read, no list.
    guard.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["s3:DeleteObject"],
        resources: [this.photosBucket.arnForObjects(`${PHOTO_PREFIX}*`)],
      }),
    );
    this.photosBucket.addEventNotification(
      s3.EventType.OBJECT_CREATED,
      new s3n.LambdaDestination(guard),
      { prefix: PHOTO_PREFIX },
    );

    Tags.of(this).add("project", "naksha");
    new CfnOutput(this, "PhotosBucketName", { value: this.photosBucket.bucketName });
    new CfnOutput(this, "PhotoGuardFailureQueue", { value: this.guardFailures.queueName });
  }
}
