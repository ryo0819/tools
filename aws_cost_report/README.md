# aws_cost_report

## 概要
- 前日のAWSの費用をサービス別に集計し、SlackかDiscordに送るスクリプト
- 直前7日の1日平均と比べて急に増えたサービスを目立たせる（既定は「平均の1.5倍以上、かつ$1以上の増加」）
- 今月の合計と、月末の予想額（Cost Explorer の予測）も出す
- クレジットと返金は既定で除く（含めると、使った分が打ち消されて増加に気づけないため）
- 依存は boto3 だけ。Lambda では標準で入っている boto3 を使うので、zipは `cost_report.py` 1ファイル

送られる文の例:
```
*AWSの費用 2026-12-26（UTC）*
この日: $8.00（前日 $3.00、直前7日の平均 $3.00）
今月の合計: $29.00（月末の予想 $1,263.50）

:warning: *急に増えたサービス*
• Amazon Bedrock: $5.00（平均 $0.00、+$5.00）

*多いサービス*
1. Amazon Bedrock: $5.00
2. Amazon Elastic Compute Cloud - Compute: $2.00
3. Amazon Simple Storage Service: $1.00
```

## 費用と注意
- Cost Explorer の API は1回 $0.01。このスクリプトは1回の実行で2回（集計と予測）呼ぶので、毎日動かすと月に約 $0.6
- Cost Explorer の日付はUTC。前日の数字は確定前の見込みのことがあり、その場合は文の最後に注意書きが付く
- 予測は、使い始めたばかりのアカウントなどでデータが足りないと出ない（その場合は省く）
- AWS の Cost Anomaly Detection（無料）も併用できる。こちらは毎日の様子を決まった時刻に知るためのもの

## ローカルで試す
1. 依存を入れる（インストール時のスクリプトを動かさず、ロックファイルの版だけを入れる）
    ```sh
    python3 -m venv .venv
    .venv/bin/pip install --only-binary :all: --no-deps -r requirements.txt
    ```
1. `ce:GetCostAndUsage` と `ce:GetCostForecast` を許可された認証情報で実行する
    ```sh
    # 画面に出すだけ
    .venv/bin/python cost_report.py --dry-run

    # Slack に送る
    WEBHOOK_URL=https://hooks.slack.com/services/... .venv/bin/python cost_report.py
    ```

| オプション | 意味 |
| --- | --- |
| `--date 2026-12-20` | 集計する日（UTC）。既定は昨日 |
| `--metric` | `UnblendedCost`（既定）, `NetUnblendedCost`, `AmortizedCost`, `NetAmortizedCost` |
| `--include-credits` | クレジットと返金も含める |
| `--spike-ratio 1.5` / `--min-delta 1` | 「急に増えた」とみなす倍率と、最低の増加額（ドル） |
| `--top 5` | 多いサービスを何件出すか |
| `--webhook-format discord` | Discord の Webhook に送る |
| `--fail-on-spike` | 急に増えたサービスがあれば終了コード2で終わる |

## AWS に置く（Lambda + EventBridge Scheduler）
`terraform/` に一式がある。毎日 9:00（日本時間）に Lambda が動き、SSM パラメータに入れた Webhook に送る。

1. デプロイする
    ```sh
    cd terraform
    terraform init
    terraform apply
    ```
1. Webhook の URL を入れる（Terraform の state に秘密を残さないよう、値は apply のあとに別に入れる）
    ```sh
    aws ssm put-parameter --name /aws-cost-report/webhook-url \
      --type SecureString --overwrite --value 'https://hooks.slack.com/services/...'
    ```
1. 試しに動かす
    ```sh
    aws lambda invoke --function-name aws-cost-report /dev/stdout
    ```

- 作るもの: Lambda（python3.14, arm64）、IAMロール2つ、EventBridge Scheduler、SSM パラメータ、CloudWatch Logs（30日保存）
- 時刻や送り先は変数で変えられる（`schedule_expression`, `webhook_format`, `spike_ratio` など。`variables.tf` を参照）
- Organizations の管理アカウントで動かすと、全メンバーアカウントの合計になる

## 開発
```sh
.venv/bin/pip install --only-binary :all: --no-deps -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pytest
```
- テストは Cost Explorer を偽物に差し替えて動く（AWSには接続しない）。送るパラメータが本物のAPIの形に合うかは botocore の Stubber で確かめている
- 同じチェックと `terraform validate` が GitHub Actions でも動く
