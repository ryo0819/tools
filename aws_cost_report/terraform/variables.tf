variable "region" {
  description = "Lambda などを置くリージョン（Cost Explorer の API 自体は us-east-1 を使う）"
  type        = string
  default     = "ap-northeast-1"
}

variable "name" {
  description = "リソース名の頭に付ける名前"
  type        = string
  default     = "aws-cost-report"
}

variable "schedule_expression" {
  description = "送る時刻（EventBridge Scheduler の書式）"
  type        = string
  default     = "cron(0 9 * * ? *)"
}

variable "schedule_timezone" {
  description = "schedule_expression のタイムゾーン"
  type        = string
  default     = "Asia/Tokyo"
}

variable "webhook_format" {
  description = "送り先の種類（slack か discord）"
  type        = string
  default     = "slack"

  validation {
    condition     = contains(["slack", "discord"], var.webhook_format)
    error_message = "webhook_format は slack か discord にしてください。"
  }
}

variable "cost_metric" {
  description = "集計する指標（UnblendedCost, NetUnblendedCost, AmortizedCost, NetAmortizedCost）"
  type        = string
  default     = "UnblendedCost"

  validation {
    condition     = contains(["UnblendedCost", "NetUnblendedCost", "AmortizedCost", "NetAmortizedCost"], var.cost_metric)
    error_message = "cost_metric が対応していない値です。"
  }
}

variable "spike_ratio" {
  description = "直前7日の平均の何倍で「急に増えた」とみなすか"
  type        = string
  default     = "1.5"
}

variable "min_delta_usd" {
  description = "平均より何ドル以上増えたら知らせるか"
  type        = string
  default     = "1"
}

variable "log_retention_days" {
  description = "Lambda のログを残す日数"
  type        = number
  default     = 30
}
