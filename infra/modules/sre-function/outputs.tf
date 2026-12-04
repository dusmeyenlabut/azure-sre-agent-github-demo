output "container_app_name" {
  description = "Name of the SRE webhook Container App"
  value       = azurerm_container_app.sre_webhook.name
}

output "container_app_fqdn" {
  description = "FQDN of the Container App ingress"
  value       = azurerm_container_app.sre_webhook.ingress[0].fqdn
}

output "webhook_url_base" {
  description = "Base webhook URL — append ?code=<secret> for the full ADO Service Hook URL"
  value       = "https://${azurerm_container_app.sre_webhook.ingress[0].fqdn}/api/sre-webhook"
}

output "webhook_secret" {
  description = "Generated webhook secret — use as ?code= query param in ADO Service Hook"
  value       = random_password.webhook_secret.result
  sensitive   = true
}
