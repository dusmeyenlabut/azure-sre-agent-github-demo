locals {
  container_app_environment_name = "cae-${var.project_name}-${var.environment_name}-${var.resource_token}"
}

# Container App Environment
resource "azurerm_container_app_environment" "main" {
  name                       = local.container_app_environment_name
  location                   = var.location
  resource_group_name        = var.resource_group_name
  log_analytics_workspace_id = var.log_analytics_workspace_id
}
