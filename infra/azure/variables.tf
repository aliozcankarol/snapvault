variable "project_suffix" {
  description = "Short unique lowercase alphanumeric suffix (4-8 chars) matching infra/aws."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{4,8}$", var.project_suffix))
    error_message = "project_suffix must be 4-8 lowercase alphanumeric characters."
  }
}

variable "location" {
  description = "Primary Azure region for Resource Group, Container Apps, Cosmos DB, and Key Vault."
  type        = string
  default     = "swedencentral"
}

variable "swa_location" {
  description = "Azure Static Web Apps region (must be one of the 5 supported SWA regions)."
  type        = string
  default     = "westeurope"

  validation {
    condition     = contains(["westus2", "centralus", "eastus2", "westeurope", "eastasia"], var.swa_location)
    error_message = "swa_location must be one of: westus2, centralus, eastus2, westeurope, eastasia."
  }
}

variable "entra_tenant_id" {
  description = "Microsoft Entra ID Tenant ID for JWT issuer/JWKS validation."
  type        = string
}

variable "entra_client_id" {
  description = "Microsoft Entra ID App Registration Client ID (audience)."
  type        = string
}

variable "api_image" {
  description = "Container image URI for the SnapVault FastAPI backend (GHCR in CI/CD)."
  type        = string
  default     = "mcr.microsoft.com/k8se/quickstart:latest"
}

variable "cosmos_free_tier_enabled" {
  description = "Enable Cosmos DB Free Tier (first 1000 RU/s and 25 GB free per subscription)."
  type        = bool
  default     = true
}

variable "tfstate_resource_group_name" {
  description = "Resource group of the Terraform remote state storage account (to read aws.tfstate)."
  type        = string
}

variable "tfstate_storage_account_name" {
  description = "Storage account name holding Terraform remote state."
  type        = string
}

variable "tfstate_container_name" {
  description = "Blob container name holding Terraform remote state."
  type        = string
  default     = "tfstate"
}

variable "aws_state_key" {
  description = "Blob key of the AWS Terraform remote state."
  type        = string
  default     = "aws.tfstate"
}

variable "tags" {
  description = "Default tags applied to all Azure resources."
  type        = map(string)
  default = {
    Project   = "snapvault"
    ManagedBy = "terraform"
  }
}
