locals {
  ca_name  = "ca-sre-webhook-${var.resource_token}"
  cae_name = "cae-sre-${var.resource_token}"
  image    = "ghcr.io/${var.github_owner}/sre-webhook:latest"
}

resource "random_password" "webhook_secret" {
  length  = 32
  special = false
}

resource "azurerm_container_app_environment" "fn" {
  name                = local.cae_name
  resource_group_name = var.resource_group_name
  location            = var.location
}

resource "azurerm_container_app" "sre_webhook" {
  name                         = local.ca_name
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.fn.id
  revision_mode                = "Single"

  secret {
    name  = "github-token"
    value = var.github_token
  }

  secret {
    name  = "webhook-secret"
    value = random_password.webhook_secret.result
  }

  registry {
    server               = "ghcr.io"
    username             = var.github_owner
    password_secret_name = "github-token"
  }

  template {
    min_replicas = 0
    max_replicas = 1

    container {
      name   = "sre-webhook"
      image  = local.image
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "ADO_BUG_TYPE"
        value = var.ado_bug_type
      }
      env {
        name  = "ADO_SRE_TAG"
        value = var.ado_sre_tag
      }
      env {
        name        = "GITHUB_TOKEN"
        secret_name = "github-token"
      }
      env {
        name  = "GITHUB_OWNER"
        value = var.github_owner
      }
      env {
        name  = "GITHUB_REPO"
        value = var.github_repo
      }
      env {
        name        = "WEBHOOK_SECRET"
        secret_name = "webhook-secret"
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "http"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].container[0].image,
    ]
  }
}
