output "s3_bucket_name" {
  description = "Name of the private AWS S3 bucket."
  value       = aws_s3_bucket.media.bucket
}

output "aws_region" {
  description = "AWS region hosting the S3 bucket and Lambda."
  value       = var.aws_region
}

output "lambda_function_name" {
  description = "Name of the S3-triggered AWS Lambda processor."
  value       = aws_lambda_function.processor.function_name
}

output "webhook_secret_arn" {
  description = "ARN of the AWS Secrets Manager webhook secret."
  value       = aws_secretsmanager_secret.webhook.arn
}

output "s3_signer_access_key_id" {
  description = "Access key ID for least-privilege S3 signer (stored in Azure Key Vault by infra/azure)."
  value       = aws_iam_access_key.s3_signer.id
  sensitive   = true
}

output "s3_signer_secret_access_key" {
  description = "Secret access key for least-privilege S3 signer (stored in Azure Key Vault by infra/azure)."
  value       = aws_iam_access_key.s3_signer.secret
  sensitive   = true
}

output "webhook_secret" {
  description = "Shared HMAC webhook secret (stored in Azure Key Vault by infra/azure)."
  value       = random_password.webhook_secret.result
  sensitive   = true
}
