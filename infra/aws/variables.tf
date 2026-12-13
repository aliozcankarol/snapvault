variable "project_suffix" {
  description = "Short unique lowercase alphanumeric suffix (4-8 chars) for globally unique resource names."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{4,8}$", var.project_suffix))
    error_message = "project_suffix must be 4-8 lowercase alphanumeric characters."
  }
}

variable "aws_region" {
  description = "AWS region for S3, Lambda, and Secrets Manager."
  type        = string
  default     = "eu-central-1"
}

variable "azure_callback_url" {
  description = "Full Azure Container Apps webhook URL (/api/webhooks/processed). Updated automatically by CI after Azure deploy."
  type        = string
  default     = ""
}

variable "frontend_url" {
  description = "Live Azure Static Web App origin URL added to S3 CORS configuration."
  type        = string
  default     = ""
}

variable "tags" {
  description = "Default tags applied to all AWS resources."
  type        = map(string)
  default = {
    Project   = "snapvault"
    ManagedBy = "terraform"
  }
}
