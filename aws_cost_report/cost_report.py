"""AWSの前日の費用をサービス別に集計し、急に増えたサービスを知らせる。

Cost Explorer の API を1日あたり2回（集計1回、月末の予想1回）呼ぶ。
1回 $0.01 かかるので、毎日動かすと月に約 $0.6 になる。

ローカルで試す:
    python cost_report.py --dry-run
Lambda では lambda_handler が呼ばれる（terraform/ を参照）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

# GetCostAndUsage と GetCostForecast で同じ指標の名前が違うので対応表を持つ
METRICS = {
    "UnblendedCost": "UNBLENDED_COST",
    "NetUnblendedCost": "NET_UNBLENDED_COST",
    "AmortizedCost": "AMORTIZED_COST",
    "NetAmortizedCost": "NET_AMORTIZED_COST",
}
DEFAULT_METRIC = "UnblendedCost"

# クレジットや返金を含めると、使った分が打ち消されて増加に気づけないので既定で除く
EXCLUDED_RECORD_TYPES = ["Credit", "Refund"]

BASELINE_DAYS = 7
ZERO = Decimal("0")


@dataclass
class ServiceCost:
    name: str
    amount: Decimal
    baseline: Decimal  # 直前7日の1日平均

    @property
    def delta(self) -> Decimal:
        return self.amount - self.baseline


@dataclass
class Report:
    target: date
    total: Decimal
    previous_total: Decimal
    baseline_total: Decimal
    month_to_date: Decimal
    month_end_forecast: Decimal | None
    estimated: bool
    top_services: list[ServiceCost] = field(default_factory=list)
    spikes: list[ServiceCost] = field(default_factory=list)


def cost_filter(include_credits: bool) -> dict | None:
    if include_credits:
        return None
    return {
        "Not": {"Dimensions": {"Key": "RECORD_TYPE", "Values": EXCLUDED_RECORD_TYPES}}
    }


def fetch_daily_costs(
    ce, start: date, end: date, metric: str, include_credits: bool
) -> tuple[dict[date, dict[str, Decimal]], set[date]]:
    """[start, end) の日ごと・サービスごとの費用と、確定前の日を返す"""
    params = {
        "TimePeriod": {"Start": start.isoformat(), "End": end.isoformat()},
        "Granularity": "DAILY",
        "Metrics": [metric],
        "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}],
    }
    flt = cost_filter(include_credits)
    if flt:
        params["Filter"] = flt

    costs: dict[date, dict[str, Decimal]] = {}
    estimated: set[date] = set()
    while True:
        resp = ce.get_cost_and_usage(**params)
        for result in resp.get("ResultsByTime", []):
            day = date.fromisoformat(result["TimePeriod"]["Start"])
            per_service = costs.setdefault(day, {})
            for group in result.get("Groups", []):
                name = group["Keys"][0]
                amount = Decimal(group["Metrics"][metric]["Amount"])
                per_service[name] = per_service.get(name, ZERO) + amount
            if result.get("Estimated"):
                estimated.add(day)
        token = resp.get("NextPageToken")
        if not token:
            break
        params["NextPageToken"] = token
    return costs, estimated


def fetch_month_end_forecast(
    ce, today: date, metric: str, include_credits: bool
) -> Decimal | None:
    """今日から月末までの予想額。データが足りないときなどは None"""
    from botocore.exceptions import ClientError

    params = {
        "TimePeriod": {
            "Start": today.isoformat(),
            "End": first_of_next_month(today).isoformat(),
        },
        "Granularity": "MONTHLY",
        "Metric": METRICS[metric],
    }
    flt = cost_filter(include_credits)
    if flt:
        params["Filter"] = flt
    try:
        resp = ce.get_cost_forecast(**params)
    except ClientError:
        # 使い始めたばかりのアカウントや月初は DataUnavailableException になる
        return None
    return Decimal(resp["Total"]["Amount"])


def first_of_next_month(day: date) -> date:
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


def build_report(
    ce,
    target: date,
    today: date,
    *,
    metric: str = DEFAULT_METRIC,
    include_credits: bool = False,
    spike_ratio: Decimal = Decimal("1.5"),
    min_delta: Decimal = Decimal("1"),
    top: int = 5,
) -> Report:
    month_start = target.replace(day=1)
    baseline_start = target - timedelta(days=BASELINE_DAYS)
    start = min(month_start, baseline_start)
    costs, estimated = fetch_daily_costs(
        ce, start, target + timedelta(days=1), metric, include_credits
    )

    day_costs = costs.get(target, {})
    baseline_days = [baseline_start + timedelta(days=i) for i in range(BASELINE_DAYS)]
    services = set(day_costs)
    for d in baseline_days:
        services.update(costs.get(d, {}))

    def baseline_of(name: str) -> Decimal:
        total = sum((costs.get(d, {}).get(name, ZERO) for d in baseline_days), ZERO)
        return total / BASELINE_DAYS

    service_costs = [
        ServiceCost(name, day_costs.get(name, ZERO), baseline_of(name))
        for name in services
    ]
    service_costs.sort(key=lambda s: s.amount, reverse=True)

    spikes = [
        s
        for s in service_costs
        if s.delta >= min_delta
        and (s.baseline == ZERO or s.amount >= s.baseline * spike_ratio)
    ]
    spikes.sort(key=lambda s: s.delta, reverse=True)

    def day_total(d: date) -> Decimal:
        return sum(costs.get(d, {}).values(), ZERO)

    month_to_date = sum(
        (day_total(d) for d in costs if month_start <= d <= target), ZERO
    )

    # 月末の予想は「昨日まで + 今日から月末までの予想」。
    # 過去の日を指定したときと、月が替わった直後（昨日が先月）は出さない
    forecast = None
    if target == today - timedelta(days=1) and target.month == today.month:
        rest = fetch_month_end_forecast(ce, today, metric, include_credits)
        if rest is not None:
            forecast = month_to_date + rest

    return Report(
        target=target,
        total=day_total(target),
        previous_total=day_total(target - timedelta(days=1)),
        baseline_total=sum((day_total(d) for d in baseline_days), ZERO) / BASELINE_DAYS,
        month_to_date=month_to_date,
        month_end_forecast=forecast,
        estimated=target in estimated,
        top_services=[s for s in service_costs if s.amount > ZERO][:top],
        spikes=spikes,
    )


def usd(amount: Decimal) -> str:
    return f"${amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,}"


def signed_usd(amount: Decimal) -> str:
    sign = "+" if amount >= ZERO else "-"
    return sign + usd(abs(amount))


def format_report(report: Report) -> str:
    lines = [
        f"*AWSの費用 {report.target.isoformat()}（UTC）*",
        f"この日: {usd(report.total)}"
        f"（前日 {usd(report.previous_total)}、"
        f"直前7日の平均 {usd(report.baseline_total)}）",
    ]
    month = f"今月の合計: {usd(report.month_to_date)}"
    if report.month_end_forecast is not None:
        month += f"（月末の予想 {usd(report.month_end_forecast)}）"
    lines.append(month)

    if report.spikes:
        lines.append("")
        lines.append(":warning: *急に増えたサービス*")
        for s in report.spikes:
            lines.append(
                f"• {s.name}: {usd(s.amount)}"
                f"（平均 {usd(s.baseline)}、{signed_usd(s.delta)}）"
            )
    else:
        lines.append("急に増えたサービスはありません。")

    if report.top_services:
        lines.append("")
        lines.append("*多いサービス*")
        for i, s in enumerate(report.top_services, 1):
            lines.append(f"{i}. {s.name}: {usd(s.amount)}")

    if report.estimated:
        lines.append("")
        lines.append("※ この日の数字はまだ確定しておらず、あとで増えることがあります。")
    return "\n".join(lines)


def webhook_payload(text: str, kind: str) -> dict:
    if kind == "discord":
        # Discord の太字は **、Slack は *
        return {"content": text.replace("*", "**")[:2000]}
    return {"text": text}


def post_webhook(url: str, text: str, kind: str = "slack") -> None:
    if not url.startswith("https://"):
        raise ValueError("Webhook の URL は https:// で始まる必要があります")
    body = json.dumps(webhook_payload(text, kind)).encode()
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"Webhook への送信に失敗しました: HTTP {resp.status}")


def utc_today() -> date:
    return datetime.now(UTC).date()


def make_ce_client():
    import boto3

    # Cost Explorer のエンドポイントは us-east-1 だけ
    return boto3.client("ce", region_name="us-east-1")


def webhook_url_from_env() -> str | None:
    """WEBHOOK_URL か、SSM パラメータ名 WEBHOOK_SSM_PARAMETER から URL を得る"""
    url = os.environ.get("WEBHOOK_URL")
    if url:
        return url
    name = os.environ.get("WEBHOOK_SSM_PARAMETER")
    if not name:
        return None
    import boto3

    ssm = boto3.client("ssm")
    return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


def settings_from_env() -> dict:
    metric = os.environ.get("COST_METRIC", DEFAULT_METRIC)
    if metric not in METRICS:
        raise ValueError(f"COST_METRIC は {', '.join(METRICS)} のどれかにしてください")
    return {
        "metric": metric,
        "include_credits": os.environ.get("INCLUDE_CREDITS", "false").lower() == "true",
        "spike_ratio": Decimal(os.environ.get("SPIKE_RATIO", "1.5")),
        "min_delta": Decimal(os.environ.get("MIN_DELTA_USD", "1")),
        "top": int(os.environ.get("TOP_SERVICES", "5")),
    }


def lambda_handler(event, context):
    today = utc_today()
    target = today - timedelta(days=1)
    report = build_report(make_ce_client(), target, today, **settings_from_env())
    text = format_report(report)
    url = webhook_url_from_env()
    if url:
        post_webhook(url, text, os.environ.get("WEBHOOK_FORMAT", "slack"))
    else:
        print(text)
    return {
        "date": target.isoformat(),
        "total": str(report.total),
        "spikes": [s.name for s in report.spikes],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--date", type=date.fromisoformat, help="集計する日（UTC、既定は昨日）"
    )
    p.add_argument("--metric", choices=sorted(METRICS), default=DEFAULT_METRIC)
    p.add_argument(
        "--include-credits",
        action="store_true",
        help="クレジットと返金も含める（既定では除く）",
    )
    p.add_argument(
        "--spike-ratio",
        type=Decimal,
        default=Decimal("1.5"),
        help="直前7日の平均の何倍で「急に増えた」とみなすか",
    )
    p.add_argument(
        "--min-delta",
        type=Decimal,
        default=Decimal("1"),
        help="平均より何ドル以上増えたら知らせるか",
    )
    p.add_argument("--top", type=int, default=5, help="多いサービスを何件出すか")
    p.add_argument("--webhook-format", choices=["slack", "discord"], default="slack")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="送信せずに画面に出す（WEBHOOK_URL があっても送らない）",
    )
    p.add_argument(
        "--fail-on-spike",
        action="store_true",
        help="急に増えたサービスがあれば終了コード2で終わる（CI向け）",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    today = utc_today()
    target = args.date or today - timedelta(days=1)
    if target >= today:
        print("--date には今日より前の日を指定してください", file=sys.stderr)
        return 1
    report = build_report(
        make_ce_client(),
        target,
        today,
        metric=args.metric,
        include_credits=args.include_credits,
        spike_ratio=args.spike_ratio,
        min_delta=args.min_delta,
        top=args.top,
    )
    text = format_report(report)
    url = None if args.dry_run else webhook_url_from_env()
    if url:
        post_webhook(url, text, args.webhook_format)
        print(f"送信しました（{args.webhook_format}）")
    else:
        print(text)
    return 2 if args.fail_on_spike and report.spikes else 0


if __name__ == "__main__":
    sys.exit(main())
