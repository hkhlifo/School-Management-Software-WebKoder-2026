"""Idempotently provision the shared SES event infrastructure in one AWS account and region.

Creates, or reconciles by stable name: the SES configuration set (TLS required, no
open/click tracking), the SNS topic (signature v2, publish limited to this configuration
set), the configuration-set event destination, an encrypted SQS queue with a dead-letter
queue subscribed to the topic, and a least-privilege IAM user for the application.
Per-school tenants and identities are created by the application, not here.

Run with a provisioning identity (never the app user):
    python -m app.cli.provision_ses_infrastructure --profile <p> --region us-east-1 \
        --account <12 digits> [--webhook-url https://api.example.com] [--write-env .env] \
        [--alarms [--alarm-email ops@example.com]]

Access keys are written only to --write-env and are never printed.
"""

import argparse
import json
from pathlib import Path
import re

import boto3
from botocore.exceptions import ClientError

PREFIX = "webkoder"
CONFIG_SET = f"{PREFIX}-notifications"
TOPIC = f"{PREFIX}-ses-events"
QUEUE = f"{PREFIX}-ses-events"
DLQ = f"{PREFIX}-ses-events-dlq"
DESTINATION = f"{PREFIX}-sns"
APP_USER = f"{PREFIX}-ses-app"
METRICS_NAMESPACE = "WebKoder/Email"
WEBHOOK_PATH = "/api/v1/providers/ses/events"
EVENT_TYPES = ["SEND", "REJECT", "BOUNCE", "COMPLAINT", "DELIVERY", "DELIVERY_DELAY", "RENDERING_FAILURE"]


def _code(exc: ClientError) -> str:
    return exc.response.get("Error", {}).get("Code", "")


def ensure_configuration_set(ses) -> None:
    try:
        ses.create_configuration_set(
            ConfigurationSetName=CONFIG_SET,
            DeliveryOptions={"TlsPolicy": "REQUIRE"},
            ReputationOptions={"ReputationMetricsEnabled": True},
            SendingOptions={"SendingEnabled": True},
            SuppressionOptions={"SuppressedReasons": ["BOUNCE", "COMPLAINT"]},
        )
    except ClientError as exc:
        if _code(exc) != "AlreadyExistsException":
            raise
    ses.put_configuration_set_delivery_options(ConfigurationSetName=CONFIG_SET, TlsPolicy="REQUIRE")


def ensure_topic(sns, region: str, account: str) -> str:
    arn = sns.create_topic(Name=TOPIC, Attributes={"SignatureVersion": "2"})["TopicArn"]
    config_set_arn = f"arn:aws:ses:{region}:{account}:configuration-set/{CONFIG_SET}"
    policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Sid": "SesConfigurationSetPublish",
            "Effect": "Allow",
            "Principal": {"Service": "ses.amazonaws.com"},
            "Action": "sns:Publish",
            "Resource": arn,
            "Condition": {
                "StringEquals": {"AWS:SourceAccount": account},
                "ArnLike": {"AWS:SourceArn": config_set_arn},
            },
        }],
    }
    sns.set_topic_attributes(TopicArn=arn, AttributeName="Policy", AttributeValue=json.dumps(policy))
    sns.set_topic_attributes(TopicArn=arn, AttributeName="SignatureVersion", AttributeValue="2")
    return arn


def ensure_event_destination(ses, topic_arn: str) -> None:
    definition = {"Enabled": True, "MatchingEventTypes": EVENT_TYPES, "SnsDestination": {"TopicArn": topic_arn}}
    try:
        ses.create_configuration_set_event_destination(
            ConfigurationSetName=CONFIG_SET, EventDestinationName=DESTINATION, EventDestination=definition,
        )
    except ClientError as exc:
        if _code(exc) != "AlreadyExistsException":
            raise
        ses.update_configuration_set_event_destination(
            ConfigurationSetName=CONFIG_SET, EventDestinationName=DESTINATION, EventDestination=definition,
        )


def ensure_queue(sqs, sns, topic_arn: str) -> tuple[str, str]:
    base = {"SqsManagedSseEnabled": "true", "MessageRetentionPeriod": "1209600"}
    dlq_url = sqs.create_queue(QueueName=DLQ, Attributes=base)["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    url = sqs.create_queue(QueueName=QUEUE, Attributes=base)["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Sid": "SesEventsTopic",
            "Effect": "Allow",
            "Principal": {"Service": "sns.amazonaws.com"},
            "Action": "sqs:SendMessage",
            "Resource": arn,
            "Condition": {"ArnEquals": {"aws:SourceArn": topic_arn}},
        }],
    }
    sqs.set_queue_attributes(QueueUrl=url, Attributes={
        **base,
        "VisibilityTimeout": "120",
        "Policy": json.dumps(policy),
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "5"}),
    })
    existing = sns.list_subscriptions_by_topic(TopicArn=topic_arn).get("Subscriptions", [])
    if not any(s.get("Endpoint") == arn for s in existing):
        # Raw delivery stays off so every message keeps its verifiable SNS signature.
        sns.subscribe(TopicArn=topic_arn, Protocol="sqs", Endpoint=arn,
                      Attributes={"RawMessageDelivery": "false"}, ReturnSubscriptionArn=True)
    return url, arn


def ensure_webhook(sns, topic_arn: str, base_url: str) -> str:
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]+)?", base_url.rstrip("/")):
        raise SystemExit("--webhook-url must be an https:// origin")
    endpoint = base_url.rstrip("/") + WEBHOOK_PATH
    existing = sns.list_subscriptions_by_topic(TopicArn=topic_arn).get("Subscriptions", [])
    if not any(s.get("Endpoint") == endpoint for s in existing):
        delivery = {"healthyRetryPolicy": {
            "numRetries": 50, "numNoDelayRetries": 3, "minDelayTarget": 20, "maxDelayTarget": 600,
            "numMinDelayRetries": 3, "numMaxDelayRetries": 30, "backoffFunction": "exponential",
        }}
        sns.subscribe(TopicArn=topic_arn, Protocol="https", Endpoint=endpoint,
                      Attributes={"RawMessageDelivery": "false", "DeliveryPolicy": json.dumps(delivery)})
    return endpoint


def app_policies(region: str, account: str, topic_arn: str, queue_arn: str) -> dict[str, dict]:
    ses = f"arn:aws:ses:{region}:{account}"
    return {
        "ses-send": {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": "ses:SendEmail",
            "Resource": [f"{ses}:identity/*", f"{ses}:configuration-set/{CONFIG_SET}", f"{ses}:tenant/*"],
        }]},
        "ses-provision": {"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Action": [
                "ses:CreateTenant", "ses:GetTenant", "ses:CreateEmailIdentity", "ses:GetEmailIdentity",
                "ses:CreateTenantResourceAssociation", "ses:ListTenantResources",
            ], "Resource": [f"{ses}:tenant/*", f"{ses}:identity/*", f"{ses}:configuration-set/{CONFIG_SET}"]},
            {"Effect": "Allow", "Action": "ses:GetAccount", "Resource": "*"},
        ]},
        "ses-events": {"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Action": [
                "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility", "sqs:GetQueueAttributes",
            ], "Resource": queue_arn},
            {"Effect": "Allow", "Action": "sns:ConfirmSubscription", "Resource": topic_arn},
        ]},
        # PutMetricData has no resource ARNs, so the namespace condition is the limit.
        "worker-metrics": {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*",
            "Condition": {"StringEquals": {"cloudwatch:namespace": METRICS_NAMESPACE}},
        }]},
    }


def ensure_app_user(iam, policies: dict[str, dict], env_path: Path | None) -> dict[str, str]:
    try:
        iam.create_user(UserName=APP_USER, Tags=[{"Key": "app", "Value": PREFIX}])
    except ClientError as exc:
        if _code(exc) != "EntityAlreadyExists":
            raise
    for name, document in policies.items():
        iam.put_user_policy(UserName=APP_USER, PolicyName=f"{PREFIX}-{name}", PolicyDocument=json.dumps(document))
    if env_path is None:
        return {}
    if iam.list_access_keys(UserName=APP_USER)["AccessKeyMetadata"]:
        print(f"{APP_USER} already has an access key; not creating another.")
        return {}
    key = iam.create_access_key(UserName=APP_USER)["AccessKey"]
    return {"AWS_ACCESS_KEY_ID": key["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": key["SecretAccessKey"]}


ALARM_TOPIC = f"{PREFIX}-ses-alarms"
# AWS reviews an account at a 5% bounce or 0.1% complaint rate; alarm before it pauses sending.
ALARMS = (
    (f"{PREFIX}-ses-bounce-rate", "AWS/SES", "Reputation.BounceRate", [], 0.05, 3600),
    (f"{PREFIX}-ses-complaint-rate", "AWS/SES", "Reputation.ComplaintRate", [], 0.001, 3600),
    (f"{PREFIX}-ses-events-dlq", "AWS/SQS", "ApproximateNumberOfMessagesVisible",
     [{"Name": "QueueName", "Value": DLQ}], 1, 300),
)


def ensure_alarms(cloudwatch, sns, email: str | None) -> str:
    """Reputation and dead-letter alarms that notify an alarm topic; email needs confirming."""
    topic_arn = sns.create_topic(Name=ALARM_TOPIC)["TopicArn"]
    if email:
        sns.subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=email)
    for name, namespace, metric, dimensions, threshold, period in ALARMS:
        cloudwatch.put_metric_alarm(
            AlarmName=name, Namespace=namespace, MetricName=metric, Dimensions=dimensions,
            Statistic="Maximum", Period=period, EvaluationPeriods=1, Threshold=threshold,
            ComparisonOperator="GreaterThanOrEqualToThreshold", TreatMissingData="notBreaching",
            AlarmActions=[topic_arn], OKActions=[topic_arn],
        )
    return topic_arn


AT_LEAST, BELOW = "GreaterThanOrEqualToThreshold", "LessThanThreshold"
# Published by app.workers.ses_dispatch when SES_METRICS_NAMESPACE is set.
# name, namespace, metric, dimensions, statistic, comparison, threshold, period, periods, missing data
WORKER_ALARMS = (
    # The worker stopped, or it cannot reach AWS.
    (f"{PREFIX}-worker-silent", METRICS_NAMESPACE, "WorkerHeartbeat", [], "Sum", BELOW, 1, 900, 2, "breaching"),
    (f"{PREFIX}-worker-failures", METRICS_NAMESPACE, "WorkerFailures", [], "Sum", AT_LEAST, 1, 300, 3, "notBreaching"),
    # Email stayed due for an hour. Quiet hours are not counted.
    (f"{PREFIX}-email-backlog", METRICS_NAMESPACE, "OldestDueEmail", [], "Minimum", AT_LEAST, 3600, 1200, 3, "notBreaching"),
    # Sends with an unknown result, waiting for SES events.
    (f"{PREFIX}-emails-held", METRICS_NAMESPACE, "EmailsHeld", [], "Maximum", AT_LEAST, 10, 3600, 1, "notBreaching"),
    (f"{PREFIX}-ses-quota", METRICS_NAMESPACE, "QuotaUsed", [], "Maximum", AT_LEAST, 80, 3600, 1, "notBreaching"),
    (f"{PREFIX}-ses-events-age", "AWS/SQS", "ApproximateAgeOfOldestMessage",
     [{"Name": "QueueName", "Value": QUEUE}], "Maximum", AT_LEAST, 1800, 300, 2, "notBreaching"),
)


def ensure_worker_alarms(cloudwatch, topic_arn: str) -> None:
    """Worker, backlog, quota and event-queue alarms on the alarm topic from ensure_alarms."""
    for name, namespace, metric, dimensions, statistic, comparison, threshold, period, periods, missing in WORKER_ALARMS:
        cloudwatch.put_metric_alarm(
            AlarmName=name, Namespace=namespace, MetricName=metric, Dimensions=dimensions,
            Statistic=statistic, Period=period, EvaluationPeriods=periods, Threshold=threshold,
            ComparisonOperator=comparison, TreatMissingData=missing,
            AlarmActions=[topic_arn], OKActions=[topic_arn],
        )


def write_env(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    keep = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    keep += [f"{name}={value}" for name, value in values.items()]
    path.write_text("\n".join(keep) + "\n", encoding="utf-8")
    path.chmod(0o600)


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision shared SES event infrastructure.")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--webhook-url")
    parser.add_argument("--write-env", type=Path)
    parser.add_argument("--alarms", action="store_true", help="Create reputation, queue and worker alarms")
    parser.add_argument("--alarm-email", help="Subscribe this address to the alarm topic")
    args = parser.parse_args()

    session = boto3.session.Session(profile_name=args.profile, region_name=args.region)
    if session.client("sts").get_caller_identity()["Account"] != args.account:
        raise SystemExit("The profile does not belong to the expected AWS account")
    ses, sns, sqs = session.client("sesv2"), session.client("sns"), session.client("sqs")

    ensure_configuration_set(ses)
    topic_arn = ensure_topic(sns, args.region, args.account)
    ensure_event_destination(ses, topic_arn)
    queue_url, queue_arn = ensure_queue(sqs, sns, topic_arn)
    webhook = ensure_webhook(sns, topic_arn, args.webhook_url) if args.webhook_url else None
    keys = ensure_app_user(session.client("iam"), app_policies(args.region, args.account, topic_arn, queue_arn),
                           args.write_env)
    if args.alarms:
        cloudwatch = session.client("cloudwatch")
        ensure_worker_alarms(cloudwatch, ensure_alarms(cloudwatch, sns, args.alarm_email))
        print(f"Alarms ensured: {', '.join(name for name, *_ in ALARMS + WORKER_ALARMS)}")

    settings = {
        "SES_ENABLED": "1",
        "SES_REGION": args.region,
        "SES_EXPECTED_ACCOUNT_ID": args.account,
        "SES_CONFIGURATION_SET": CONFIG_SET,
        "SES_EVENTS_TOPIC_ARN": topic_arn,
        "SES_EVENTS_QUEUE_URL": queue_url,
        "AWS_DEFAULT_REGION": args.region,
        "SES_LIVE_SENDING": "0",
        **({"SES_METRICS_NAMESPACE": METRICS_NAMESPACE} if args.alarms else {}),
    }
    if args.write_env:
        write_env(args.write_env, {**settings, **keys})
        # Values stay in the env file only; report names so nothing account-specific is echoed.
        print(json.dumps({"written": sorted(settings), "app_user": APP_USER, "webhook": bool(webhook),
                          "keys_written": bool(keys)}, indent=2))
        return
    print(json.dumps({**settings, "webhook": webhook, "app_user": APP_USER}, indent=2))


if __name__ == "__main__":
    main()
