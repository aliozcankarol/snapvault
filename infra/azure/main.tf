data "azurerm_client_config" "current" {}

# Read AWS outputs (bucket, region, least-privilege signer credentials, webhook secret) from remote state
data "terraform_remote_state" "aws" {
  backend = "azurerm"
  config = {
    resource_group_name  = var.tfstate_resource_group_name
    storage_account_name = var.tfstate_storage_account_name
    container_name       = var.tfstate_container_name
    key                  = var.aws_state_key
    use_azuread_auth     = true
  }
}

# 1. Resource Group
resource "azurerm_resource_group" "main" {
  name     = "rg-snapvault-${var.project_suffix}"
  location = var.location
  tags     = var.tags
}

# 2. User-Assigned Managed Identity for Azure Container Apps API
resource "azurerm_user_assigned_identity" "api" {
  name                = "id-snapvault-api-${var.project_suffix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = var.tags
}

# 3. Azure Key Vault (RBAC-enabled, zero secrets in repo or plain app settings)
resource "azurerm_key_vault" "main" {
  name                       = "kv-snapvault-${var.project_suffix}"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = false
  tags                       = var.tags
}

resource "azurerm_role_assignment" "terraform_kv_officer" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "api_kv_secrets_user" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.api.principal_id
}

# Allow Azure RBAC propagation before writing/reading Key Vault secrets
resource "time_sleep" "wait_for_rbac" {
  create_duration = "30s"

  depends_on = [
    azurerm_role_assignment.terraform_kv_officer,
    azurerm_role_assignment.api_kv_secrets_user,
  ]
}

# 4. Azure Cosmos DB (NoSQL Free Tier, 400 RU/s)
resource "azurerm_cosmosdb_account" "main" {
  name                = "cosmos-snapvault-${var.project_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  offer_type          = "Standard"
  kind                = "GlobalDocumentDB"
  free_tier_enabled   = var.cosmos_free_tier_enabled

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = azurerm_resource_group.main.location
    failover_priority = 0
  }

  tags = var.tags
}

resource "azurerm_cosmosdb_sql_database" "main" {
  name                = "snapvault"
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.main.name
  throughput          = 400
}

resource "azurerm_cosmosdb_sql_container" "items" {
  name                  = "items"
  resource_group_name   = azurerm_resource_group.main.name
  account_name          = azurerm_cosmosdb_account.main.name
  database_name         = azurerm_cosmosdb_sql_database.main.name
  partition_key_paths   = ["/owner_id"]
  partition_key_version = 2
}

# 5. Store all sensitive credentials inside Azure Key Vault
resource "azurerm_key_vault_secret" "cosmos_primary_key" {
  name         = "cosmos-primary-key"
  value        = azurerm_cosmosdb_account.main.primary_key
  key_vault_id = azurerm_key_vault.main.id

  depends_on = [time_sleep.wait_for_rbac]
}

resource "azurerm_key_vault_secret" "aws_access_key_id" {
  name         = "aws-access-key-id"
  value        = data.terraform_remote_state.aws.outputs.s3_signer_access_key_id
  key_vault_id = azurerm_key_vault.main.id

  depends_on = [time_sleep.wait_for_rbac]
}

resource "azurerm_key_vault_secret" "aws_secret_access_key" {
  name         = "aws-secret-access-key"
  value        = data.terraform_remote_state.aws.outputs.s3_signer_secret_access_key
  key_vault_id = azurerm_key_vault.main.id

  depends_on = [time_sleep.wait_for_rbac]
}

resource "azurerm_key_vault_secret" "webhook_secret" {
  name         = "webhook-secret"
  value        = data.terraform_remote_state.aws.outputs.webhook_secret
  key_vault_id = azurerm_key_vault.main.id

  depends_on = [time_sleep.wait_for_rbac]
}

# 6. Azure Static Web App (Frontend Hosting - Free Tier)
resource "azurerm_static_web_app" "frontend" {
  name                = "swa-snapvault-${var.project_suffix}"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.swa_location
  sku_tier            = "Free"
  sku_size            = "Free"
  tags                = var.tags
}

# 7. Azure Container Apps (Scale-to-Zero Backend API)
resource "azurerm_log_analytics_workspace" "main" {
  name                = "law-snapvault-${var.project_suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = var.tags
}

resource "azurerm_container_app_environment" "main" {
  name                       = "cae-snapvault-${var.project_suffix}"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  tags                       = var.tags
}

resource "azurerm_container_app" "api" {
  name                         = "ca-snapvault-api-${var.project_suffix}"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.api.id]
  }

  secret {
    name                = "cosmos-key"
    key_vault_secret_id = azurerm_key_vault_secret.cosmos_primary_key.versionless_id
    identity            = azurerm_user_assigned_identity.api.id
  }

  secret {
    name                = "aws-access-key-id"
    key_vault_secret_id = azurerm_key_vault_secret.aws_access_key_id.versionless_id
    identity            = azurerm_user_assigned_identity.api.id
  }

  secret {
    name                = "aws-secret-access-key"
    key_vault_secret_id = azurerm_key_vault_secret.aws_secret_access_key.versionless_id
    identity            = azurerm_user_assigned_identity.api.id
  }

  secret {
    name                = "webhook-secret"
    key_vault_secret_id = azurerm_key_vault_secret.webhook_secret.versionless_id
    identity            = azurerm_user_assigned_identity.api.id
  }

  template {
    min_replicas = 0
    max_replicas = 2

    container {
      name   = "snapvault-api"
      image  = var.api_image
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "ENTRA_TENANT_ID"
        value = var.entra_tenant_id
      }

      env {
        name  = "ENTRA_CLIENT_ID"
        value = var.entra_client_id
      }

      env {
        name  = "COSMOS_ENDPOINT"
        value = azurerm_cosmosdb_account.main.endpoint
      }

      env {
        name        = "COSMOS_KEY"
        secret_name = "cosmos-key"
      }

      env {
        name  = "COSMOS_DATABASE"
        value = azurerm_cosmosdb_sql_database.main.name
      }

      env {
        name  = "COSMOS_CONTAINER"
        value = azurerm_cosmosdb_sql_container.items.name
      }

      env {
        name  = "AWS_REGION"
        value = data.terraform_remote_state.aws.outputs.aws_region
      }

      env {
        name  = "AWS_S3_BUCKET"
        value = data.terraform_remote_state.aws.outputs.s3_bucket_name
      }

      env {
        name        = "AWS_ACCESS_KEY_ID"
        secret_name = "aws-access-key-id"
      }

      env {
        name        = "AWS_SECRET_ACCESS_KEY"
        secret_name = "aws-secret-access-key"
      }

      env {
        name        = "WEBHOOK_SECRET"
        secret_name = "webhook-secret"
      }

      env {
        name  = "ALLOWED_ORIGINS"
        value = "https://${azurerm_static_web_app.frontend.default_host_name},http://localhost:5173"
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "auto"

    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }

  depends_on = [
    time_sleep.wait_for_rbac,
    azurerm_key_vault_secret.cosmos_primary_key,
    azurerm_key_vault_secret.aws_access_key_id,
    azurerm_key_vault_secret.aws_secret_access_key,
    azurerm_key_vault_secret.webhook_secret,
  ]
}
