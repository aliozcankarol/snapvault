output "resource_group_name" {
  description = "Azure Resource Group name."
  value       = azurerm_resource_group.main.name
}

output "backend_api_url" {
  description = "Public HTTPS URL of the Azure Container Apps backend API."
  value       = "https://${azurerm_container_app.api.ingress[0].fqdn}"
}

output "frontend_url" {
  description = "Public HTTPS URL of the Azure Static Web App."
  value       = "https://${azurerm_static_web_app.frontend.default_host_name}"
}

output "static_web_app_name" {
  description = "Name of the Azure Static Web App resource."
  value       = azurerm_static_web_app.frontend.name
}

output "key_vault_name" {
  description = "Name of the Azure Key Vault storing all backend secrets."
  value       = azurerm_key_vault.main.name
}

output "cosmos_endpoint" {
  description = "Endpoint URI of the Azure Cosmos DB account."
  value       = azurerm_cosmosdb_account.main.endpoint
}
