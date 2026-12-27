import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cost_report  # noqa: E402

TODAY = date(2026, 12, 27)
TARGET = date(2026, 12, 26)


class FakeCE:
    """Cost Explorer の代わり。日ごと・サービスごとの金額を返す"""

    def __init__(self, daily, estimated=(), forecast="100", page_size=None):
        self.daily = daily  # {date: {service: "金額"}}
        self.estimated = set(estimated)
        self.forecast = forecast
        self.page_size = page_size
        self.usage_calls = []
        self.forecast_calls = []

    def get_cost_and_usage(self, **params):
        self.usage_calls.append(params)
        metric = params["Metrics"][0]
        start = date.fromisoformat(params["TimePeriod"]["Start"])
        end = date.fromisoformat(params["TimePeriod"]["End"])
        days = [start + timedelta(days=i) for i in range((end - start).days)]
        offset = int(params.get("NextPageToken", 0))
        size = self.page_size or len(days)
        results = [
            {
                "TimePeriod": {
                    "Start": d.isoformat(),
                    "End": (d + timedelta(days=1)).isoformat(),
                },
                "Groups": [
                    {"Keys": [name], "Metrics": {metric: {"Amount": amount}}}
                    for name, amount in self.daily.get(d, {}).items()
                ],
                "Estimated": d in self.estimated,
            }
            for d in days[offset : offset + size]
        ]
        resp = {"ResultsByTime": results}
        if offset + size < len(days):
            resp["NextPageToken"] = str(offset + size)
        return resp

    def get_cost_forecast(self, **params):
        self.forecast_calls.append(params)
        if self.forecast is None:
            raise ClientError(
                {"Error": {"Code": "DataUnavailableException", "Message": "no"}},
                "GetCostForecast",
            )
        return {"Total": {"Amount": self.forecast, "Unit": "USD"}}


def steady_week(**extra_today):
    """直前7日は EC2 $2 と S3 $1 で一定。対象日だけ extra_today で上書き"""
    daily = {}
    for i in range(1, 8):
        daily[TARGET - timedelta(days=i)] = {
            "Amazon Elastic Compute Cloud - Compute": "2",
            "Amazon Simple Storage Service": "1",
        }
    daily[TARGET] = {
        "Amazon Elastic Compute Cloud - Compute": "2",
        "Amazon Simple Storage Service": "1",
        **extra_today,
    }
    return daily


def test_no_spike_when_costs_are_flat():
    report = cost_report.build_report(FakeCE(steady_week()), TARGET, TODAY)
    assert report.total == Decimal("3")
    assert report.previous_total == Decimal("3")
    assert report.baseline_total == Decimal("3")
    assert report.spikes == []


def test_spike_detected_for_jump_and_new_service():
    daily = steady_week(
        **{
            "Amazon Elastic Compute Cloud - Compute": "8",
            "Amazon Bedrock": "5",
            "AWS Key Management Service": "0.5",  # 新しいが少額なので知らせない
        }
    )
    report = cost_report.build_report(FakeCE(daily), TARGET, TODAY)
    names = [s.name for s in report.spikes]
    assert names == ["Amazon Elastic Compute Cloud - Compute", "Amazon Bedrock"]
    ec2 = report.spikes[0]
    assert ec2.baseline == Decimal("2")
    assert ec2.delta == Decimal("6")


def test_small_increase_below_min_delta_is_ignored():
    # 3倍だが増えたのは $0.40 だけ
    daily = steady_week(**{"Amazon Simple Storage Service": "0.6"})
    for d in daily:
        if d != TARGET:
            daily[d]["Amazon Simple Storage Service"] = "0.2"
    report = cost_report.build_report(FakeCE(daily), TARGET, TODAY)
    assert report.spikes == []


def test_one_request_covers_month_and_baseline():
    ce = FakeCE(steady_week())
    cost_report.build_report(ce, TARGET, TODAY)
    assert len(ce.usage_calls) == 1
    period = ce.usage_calls[0]["TimePeriod"]
    assert period == {"Start": "2026-12-01", "End": "2026-12-27"}


def test_baseline_reaches_into_previous_month_early_in_month():
    ce = FakeCE({})
    cost_report.build_report(ce, date(2026, 12, 3), date(2026, 12, 4))
    period = ce.usage_calls[0]["TimePeriod"]
    assert period == {"Start": "2026-11-26", "End": "2026-12-04"}


def test_month_to_date_counts_only_this_month():
    daily = {
        date(2026, 11, 30): {"Amazon S3": "50"},
        date(2026, 12, 1): {"Amazon S3": "1"},
        date(2026, 12, 2): {"Amazon S3": "2"},
    }
    report = cost_report.build_report(
        FakeCE(daily, forecast="10"), date(2026, 12, 2), date(2026, 12, 3)
    )
    assert report.month_to_date == Decimal("3")
    assert report.month_end_forecast == Decimal("13")


def test_credits_and_refunds_are_excluded_by_default():
    ce = FakeCE(steady_week())
    cost_report.build_report(ce, TARGET, TODAY)
    flt = ce.usage_calls[0]["Filter"]
    assert flt["Not"]["Dimensions"]["Values"] == ["Credit", "Refund"]
    assert ce.forecast_calls[0]["Filter"] == flt

    ce = FakeCE(steady_week())
    cost_report.build_report(ce, TARGET, TODAY, include_credits=True)
    assert "Filter" not in ce.usage_calls[0]


def test_forecast_uses_matching_metric_name_and_period():
    ce = FakeCE(steady_week())
    cost_report.build_report(ce, TARGET, TODAY, metric="AmortizedCost")
    assert ce.usage_calls[0]["Metrics"] == ["AmortizedCost"]
    call = ce.forecast_calls[0]
    assert call["Metric"] == "AMORTIZED_COST"
    assert call["TimePeriod"] == {"Start": "2026-12-27", "End": "2027-01-01"}


def test_forecast_unavailable_is_not_an_error():
    report = cost_report.build_report(
        FakeCE(steady_week(), forecast=None), TARGET, TODAY
    )
    assert report.month_end_forecast is None
    assert "月末の予想" not in cost_report.format_report(report)


def test_no_forecast_for_past_dates_or_first_of_month():
    ce = FakeCE(steady_week())
    cost_report.build_report(ce, TARGET - timedelta(days=3), TODAY)
    assert ce.forecast_calls == []

    ce = FakeCE({})
    cost_report.build_report(ce, date(2026, 11, 30), date(2026, 12, 1))
    assert ce.forecast_calls == []


def test_pagination_is_followed():
    ce = FakeCE(steady_week(**{"Amazon Bedrock": "5"}), page_size=4)
    report = cost_report.build_report(ce, TARGET, TODAY)
    assert len(ce.usage_calls) > 1
    assert [s.name for s in report.spikes] == ["Amazon Bedrock"]


def test_format_report_text():
    daily = steady_week(**{"Amazon Bedrock": "5"})
    report = cost_report.build_report(
        FakeCE(daily, estimated=[TARGET], forecast="1234.5"), TARGET, TODAY
    )
    text = cost_report.format_report(report)
    assert "*AWSの費用 2026-12-26（UTC）*" in text
    assert "この日: $8.00（前日 $3.00、直前7日の平均 $3.00）" in text
    assert "• Amazon Bedrock: $5.00（平均 $0.00、+$5.00）" in text
    assert "1. Amazon Bedrock: $5.00" in text
    assert "まだ確定しておらず" in text
    # 今月 = 12/1〜12/26 のうちデータがある 12/19〜12/26
    assert "今月の合計: $29.00（月末の予想 $1,263.50）" in text


def test_format_report_without_spikes():
    report = cost_report.build_report(FakeCE(steady_week()), TARGET, TODAY)
    text = cost_report.format_report(report)
    assert "急に増えたサービスはありません。" in text
    assert "確定しておらず" not in text


def test_webhook_payloads():
    assert cost_report.webhook_payload("*a*", "slack") == {"text": "*a*"}
    assert cost_report.webhook_payload("*a*", "discord") == {"content": "**a**"}


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_post_webhook_sends_json(monkeypatch):
    sent = {}

    def fake_urlopen(req, timeout):
        sent["url"] = req.full_url
        sent["body"] = json.loads(req.data)
        sent["type"] = req.get_header("Content-type")
        return FakeResponse()

    monkeypatch.setattr(cost_report.urllib.request, "urlopen", fake_urlopen)
    cost_report.post_webhook("https://hooks.example.com/x", "hello")
    assert sent == {
        "url": "https://hooks.example.com/x",
        "body": {"text": "hello"},
        "type": "application/json",
    }


def test_post_webhook_rejects_non_https():
    with pytest.raises(ValueError):
        cost_report.post_webhook("http://hooks.example.com/x", "hello")


def test_cli_dry_run_prints_and_does_not_send(monkeypatch, capsys):
    monkeypatch.setattr(cost_report, "make_ce_client", lambda: FakeCE(steady_week()))
    monkeypatch.setattr(cost_report, "utc_today", lambda: TODAY)
    monkeypatch.setenv("WEBHOOK_URL", "https://hooks.example.com/x")
    monkeypatch.setattr(
        cost_report, "post_webhook", lambda *a: pytest.fail("送信してはいけない")
    )
    assert cost_report.main(["--dry-run"]) == 0
    assert "AWSの費用 2026-12-26" in capsys.readouterr().out


def test_cli_fail_on_spike(monkeypatch, capsys):
    ce = FakeCE(steady_week(**{"Amazon Bedrock": "5"}))
    monkeypatch.setattr(cost_report, "make_ce_client", lambda: ce)
    monkeypatch.setattr(cost_report, "utc_today", lambda: TODAY)
    assert cost_report.main(["--dry-run", "--fail-on-spike"]) == 2


def test_cli_rejects_today_or_later(monkeypatch, capsys):
    monkeypatch.setattr(cost_report, "utc_today", lambda: TODAY)
    assert cost_report.main(["--date", TODAY.isoformat()]) == 1


def test_lambda_handler_reads_webhook_from_ssm(monkeypatch):
    monkeypatch.setattr(cost_report, "make_ce_client", lambda: FakeCE(steady_week()))
    monkeypatch.setattr(cost_report, "utc_today", lambda: TODAY)
    monkeypatch.delenv("WEBHOOK_URL", raising=False)
    monkeypatch.setenv("WEBHOOK_SSM_PARAMETER", "/aws-cost-report/webhook-url")
    monkeypatch.setenv("WEBHOOK_FORMAT", "discord")

    class FakeSSM:
        def get_parameter(self, Name, WithDecryption):
            assert Name == "/aws-cost-report/webhook-url"
            assert WithDecryption is True
            return {"Parameter": {"Value": "https://hooks.example.com/ssm"}}

    import boto3

    monkeypatch.setattr(boto3, "client", lambda name: FakeSSM())
    sent = []
    monkeypatch.setattr(cost_report, "post_webhook", lambda *a: sent.append(a))

    result = cost_report.lambda_handler({}, None)
    assert result == {"date": "2026-12-26", "total": "3", "spikes": []}
    assert sent[0][0] == "https://hooks.example.com/ssm"
    assert sent[0][2] == "discord"


def test_settings_reject_unknown_metric(monkeypatch):
    monkeypatch.setenv("COST_METRIC", "BlendedCost")
    with pytest.raises(ValueError):
        cost_report.settings_from_env()


def test_requests_match_real_cost_explorer_api():
    """botocore の Stubber で、送るパラメータが本物の API の形に合うか確かめる"""
    import boto3
    from botocore.stub import Stubber

    ce = boto3.client(
        "ce",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    stubber = Stubber(ce)
    metric_filter = cost_report.cost_filter(False)
    stubber.add_response(
        "get_cost_and_usage",
        {
            "ResultsByTime": [
                {
                    "TimePeriod": {"Start": "2026-12-26", "End": "2026-12-27"},
                    "Groups": [
                        {
                            "Keys": ["Amazon Bedrock"],
                            "Metrics": {
                                "UnblendedCost": {"Amount": "5", "Unit": "USD"}
                            },
                        }
                    ],
                    "Estimated": True,
                }
            ]
        },
        {
            "TimePeriod": {"Start": "2026-12-01", "End": "2026-12-27"},
            "Granularity": "DAILY",
            "Metrics": ["UnblendedCost"],
            "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}],
            "Filter": metric_filter,
        },
    )
    stubber.add_response(
        "get_cost_forecast",
        {"Total": {"Amount": "20", "Unit": "USD"}},
        {
            "TimePeriod": {"Start": "2026-12-27", "End": "2027-01-01"},
            "Granularity": "MONTHLY",
            "Metric": "UNBLENDED_COST",
            "Filter": metric_filter,
        },
    )
    with stubber:
        report = cost_report.build_report(ce, TARGET, TODAY)
    stubber.assert_no_pending_responses()
    assert report.total == Decimal("5")
    assert report.month_end_forecast == Decimal("25")
    assert report.estimated is True
