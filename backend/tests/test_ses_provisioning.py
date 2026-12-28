"""SES provisioning CLI: alarm definitions with SDK stubs. No AWS access."""

import boto3
from botocore.stub import Stubber

from app.cli.provision_ses_infrastructure import ALARM_TOPIC, DLQ, ensure_alarms

TOPIC_ARN = f"arn:aws:sns:us-east-1:123456789012:{ALARM_TOPIC}"


def _alarm(name, namespace, metric, dimensions, threshold, period):
    return {
        "AlarmName": name, "Namespace": namespace, "MetricName": metric, "Dimensions": dimensions,
        "Statistic": "Maximum", "Period": period, "EvaluationPeriods": 1, "Threshold": threshold,
        "ComparisonOperator": "GreaterThanOrEqualToThreshold", "TreatMissingData": "notBreaching",
        "AlarmActions": [TOPIC_ARN], "OKActions": [TOPIC_ARN],
    }


def test_alarms_cover_reputation_and_dead_letters(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    sns = boto3.client("sns", region_name="us-east-1")
    cloudwatch = boto3.client("cloudwatch", region_name="us-east-1")
    sns_stub, cw_stub = Stubber(sns), Stubber(cloudwatch)
    sns_stub.add_response("create_topic", {"TopicArn": TOPIC_ARN}, {"Name": ALARM_TOPIC})
    sns_stub.add_response(
        "subscribe", {"SubscriptionArn": "pending confirmation"},
        {"TopicArn": TOPIC_ARN, "Protocol": "email", "Endpoint": "ops@example.com"},
    )
    for expected in (
        _alarm("webkoder-ses-bounce-rate", "AWS/SES", "Reputation.BounceRate", [], 0.05, 3600),
        _alarm("webkoder-ses-complaint-rate", "AWS/SES", "Reputation.ComplaintRate", [], 0.001, 3600),
        _alarm("webkoder-ses-events-dlq", "AWS/SQS", "ApproximateNumberOfMessagesVisible",
               [{"Name": "QueueName", "Value": DLQ}], 1, 300),
    ):
        cw_stub.add_response("put_metric_alarm", {}, expected)
    with sns_stub, cw_stub:
        assert ensure_alarms(cloudwatch, sns, "ops@example.com") == TOPIC_ARN
    sns_stub.assert_no_pending_responses()
    cw_stub.assert_no_pending_responses()
