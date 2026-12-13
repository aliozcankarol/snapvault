locals {
  cors_origins = distinct(compact([
    "http://localhost:5173",
    "https://*.azurestaticapps.net",
    var.frontend_url,
  ]))
}

# 1. Private Amazon S3 Bucket for uploaded media & documents
resource "aws_s3_bucket" "media" {
  bucket        = "snapvault-media-${var.project_suffix}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "media" {
  bucket = aws_s3_bucket.media.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "media" {
  bucket = aws_s3_bucket.media.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_cors_configuration" "media" {
  bucket = aws_s3_bucket.media.id

  cors_rule {
    allowed_headers = ["*"]
    allowed_methods = ["PUT", "GET", "HEAD"]
    allowed_origins = local.cors_origins
    expose_headers  = ["ETag"]
    max_age_seconds = 3000
  }
}

# 2. Shared HMAC Webhook Secret stored in AWS Secrets Manager
resource "random_password" "webhook_secret" {
  length  = 48
  special = false
}

resource "aws_secretsmanager_secret" "webhook" {
  name                    = "snapvault/${var.project_suffix}/webhook-secret"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "webhook" {
  secret_id     = aws_secretsmanager_secret.webhook.id
  secret_string = random_password.webhook_secret.result
}

# 3. Least-privilege IAM user used by Azure Backend API to generate Pre-Signed URLs
resource "aws_iam_user" "s3_signer" {
  name = "snapvault-s3-signer-${var.project_suffix}"
}

resource "aws_iam_user_policy" "s3_signer" {
  name = "snapvault-s3-presign-policy"
  user = aws_iam_user.s3_signer.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowScopedUploadReadDelete"
        Effect = "Allow"
        Action = [
          "s3:PutObject",
          "s3:GetObject",
          "s3:DeleteObject",
        ]
        Resource = "${aws_s3_bucket.media.arn}/uploads/*"
      }
    ]
  })
}

resource "aws_iam_access_key" "s3_signer" {
  user = aws_iam_user.s3_signer.name
}

# 4. Event-Driven AWS Lambda triggered by S3 ObjectCreated:* on uploads/
data "archive_file" "processor" {
  type        = "zip"
  source_file = "${path.module}/../../lambda/processor/handler.py"
  output_path = "${path.module}/.build/processor.zip"
}

resource "aws_cloudwatch_log_group" "processor" {
  name              = "/aws/lambda/snapvault-processor-${var.project_suffix}"
  retention_in_days = 7
}

resource "aws_iam_role" "lambda_exec" {
  name = "snapvault-lambda-role-${var.project_suffix}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy" "lambda_exec" {
  name = "snapvault-lambda-least-privilege"
  role = aws_iam_role.lambda_exec.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "CloudWatchLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.processor.arn}:*"
      },
      {
        Sid      = "ReadUploadedObjects"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.media.arn}/uploads/*"
      },
      {
        Sid      = "ReadWebhookSecret"
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.webhook.arn
      }
    ]
  })
}

resource "aws_lambda_function" "processor" {
  function_name    = "snapvault-processor-${var.project_suffix}"
  role             = aws_iam_role.lambda_exec.arn
  runtime          = "python3.12"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.processor.output_path
  source_code_hash = data.archive_file.processor.output_base64sha256
  timeout          = 30
  memory_size      = 128

  environment {
    variables = {
      AZURE_CALLBACK_URL = var.azure_callback_url
      WEBHOOK_SECRET_ARN = aws_secretsmanager_secret.webhook.arn
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.processor,
    aws_iam_role_policy.lambda_exec,
  ]
}

resource "aws_lambda_permission" "allow_s3" {
  statement_id  = "AllowExecutionFromS3Bucket"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.processor.function_name
  principal     = "s3.amazonaws.com"
  source_arn    = aws_s3_bucket.media.arn
}

resource "aws_s3_bucket_notification" "media_upload" {
  bucket = aws_s3_bucket.media.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.processor.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "uploads/"
  }

  depends_on = [aws_lambda_permission.allow_s3]
}
