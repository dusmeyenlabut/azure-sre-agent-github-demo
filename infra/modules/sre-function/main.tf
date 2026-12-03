locals {
  fn_name = "func-sre-webhook-${var.resource_token}"
  st_name = "stfnsre${var.resource_token}"
}

# Storage account required by the Functions runtime
resource "azurerm_storage_account" "fn" {
  name                     = local.st_name
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
}

# Consumption plan (Linux Y1)
resource "azurerm_service_plan" "fn" {
  name                = "asp-sre-fn-${var.resource_token}"
  resource_group_name = var.resource_group_name
  location            = var.location
  os_type             = "Linux"
  sku_name            = "Y1"
}

# Key Vault secrets — written at deploy time, referenced via KV references in app settings
resource "azurerm_key_vault_secret" "ado_pat" {
  name         = "sre-fn-ado-pat"
  value        = var.ado_pat
  key_vault_id = var.key_vault_id
}

resource "azurerm_key_vault_secret" "github_token" {
  name         = "sre-fn-github-token"
  value        = var.github_token
  key_vault_id = var.key_vault_id
}

resource "azurerm_key_vault_secret" "agent_key" {
  name         = "sre-fn-coding-agent-key"
  value        = var.coding_agent_key
  key_vault_id = var.key_vault_id
}

# Function App (Python 3.11, system-assigned identity for KV access)
resource "azurerm_linux_function_app" "sre_webhook" {
  name                       = local.fn_name
  resource_group_name        = var.resource_group_name
  location                   = var.location
  storage_account_name       = azurerm_storage_account.fn.name
  storage_account_access_key = azurerm_storage_account.fn.primary_access_key
  service_plan_id            = azurerm_service_plan.fn.id

  identity {
    type = "SystemAssigned"
  }

  site_config {
    application_stack {
      python_version = "3.11"
    }
    # Enable remote build so pip install runs on Azure during zip deploy
    app_command_line = ""
  }

  app_settings = {
    FUNCTIONS_WORKER_RUNTIME = "python"

    APPLICATIONINSIGHTS_CONNECTION_STRING = var.app_insights_connection_string

    # Remote build on zip deploy
    SCM_DO_BUILD_DURING_DEPLOYMENT = "true"
    ENABLE_ORYX_BUILD              = "true"

    # ADO — PAT via Key Vault reference
    ADO_ORG        = var.ado_org
    ADO_PAT        = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.ado_pat.versionless_id})"
    ADO_PROJECT    = var.ado_project
    ADO_BUG_TYPE   = var.ado_bug_type
    ADO_STORY_TYPE = var.ado_story_type
    ADO_SRE_TAG    = var.ado_sre_tag

    # GitHub — token via Key Vault reference
    GITHUB_TOKEN = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.github_token.versionless_id})"
    GITHUB_OWNER = var.github_owner
    GITHUB_REPO  = var.github_repo

    # Coding agent — key via Key Vault reference
    CODING_AGENT_URL   = var.coding_agent_url
    CODING_AGENT_KEY   = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.agent_key.versionless_id})"
    CODING_AGENT_MODEL = var.coding_agent_model
  }

  depends_on = [
    azurerm_key_vault_secret.ado_pat,
    azurerm_key_vault_secret.github_token,
    azurerm_key_vault_secret.agent_key,
  ]
}

# Grant the Function App's system identity read access to Key Vault secrets
resource "azurerm_role_assignment" "fn_kv_secrets_user" {
  scope                = var.key_vault_id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_linux_function_app.sre_webhook.identity[0].principal_id
}
