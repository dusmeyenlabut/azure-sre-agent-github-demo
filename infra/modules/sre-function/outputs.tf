output "function_app_name" {
  description = "Name of the SRE webhook Function App"
  value       = azurerm_linux_function_app.sre_webhook.name
}

output "function_app_hostname" {
  description = "Default hostname of the Function App"
  value       = azurerm_linux_function_app.sre_webhook.default_hostname
}

output "webhook_url_base" {
  description = "Base URL for the sre-webhook endpoint (append the function key)"
  value       = "https://${azurerm_linux_function_app.sre_webhook.default_hostname}/api/sre-webhook"
}
