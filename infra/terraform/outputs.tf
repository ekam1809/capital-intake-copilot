output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "gateway_url" {
  description = "Public URL for the custom connector host."
  value       = "https://${azurerm_container_app.gateway.ingress[0].fqdn}"
}

output "api_internal_fqdn" {
  value = azurerm_container_app.api.ingress[0].fqdn
}

output "openai_endpoint" {
  value = azurerm_cognitive_account.openai.endpoint
}

output "search_endpoint" {
  value = "https://${azurerm_search_service.main.name}.search.windows.net"
}

output "key_vault_name" {
  value = azurerm_key_vault.main.name
}

output "postgres_fqdn" {
  value = azurerm_postgresql_flexible_server.main.fqdn
}

output "log_analytics_workspace_id" {
  value = azurerm_log_analytics_workspace.main.workspace_id
}
