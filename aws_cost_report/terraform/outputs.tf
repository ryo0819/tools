output "lambda_function_name" {
  description = "手動で試すときに aws lambda invoke で指定する名前"
  value       = aws_lambda_function.this.function_name
}

output "webhook_ssm_parameter" {
  description = "Webhook の URL を入れる SSM パラメータ名"
  value       = aws_ssm_parameter.webhook_url.name
}
