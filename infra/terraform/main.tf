locals {
  base = "${var.name_prefix}-${var.environment}"
  # Globally-unique names need a short random suffix.
  suffix = random_string.suffix.result
  tags = merge(var.tags, {
    application = "capital-intake-copilot"
    environment = var.environment
    managed_by  = "terraform"
  })
}

data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 5
  upper   = false
  special = false
}

resource "random_password" "postgres_admin" {
  length           = 32
  special          = true
  override_special = "!#%*-_=+"
}

resource "random_password" "gateway_shared_secret" {
  length  = 48
  special = false
}

resource "random_password" "gateway_api_key" {
  length  = 40
  special = false
}

# ----------------------------------------------------------------------------- resource group
resource "azurerm_resource_group" "main" {
  name     = "rg-${local.base}"
  location = var.location
  tags     = local.tags
}

# ----------------------------------------------------------------------------- observability
resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-${local.base}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = var.log_retention_days
  tags                = local.tags
}

# ----------------------------------------------------------------------------- identity
resource "azurerm_user_assigned_identity" "app" {
  name                = "id-${local.base}-app"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

# ----------------------------------------------------------------------------- key vault
resource "azurerm_key_vault" "main" {
  name                       = "kv-${local.base}-${local.suffix}"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  enable_rbac_authorization  = true
  purge_protection_enabled   = var.environment == "prod"
  soft_delete_retention_days = 30
  tags                       = local.tags
}

resource "azurerm_role_assignment" "kv_admin_deployer" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "kv_reader_app" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}

resource "azurerm_monitor_diagnostic_setting" "kv" {
  name                       = "diag-kv"
  target_resource_id         = azurerm_key_vault.main.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  enabled_log {
    category = "AuditEvent"
  }
  metric {
    category = "AllMetrics"
  }
}

# ----------------------------------------------------------------------------- Azure OpenAI
resource "azurerm_cognitive_account" "openai" {
  name                          = "oai-${local.base}-${local.suffix}"
  location                      = var.openai_location
  resource_group_name           = azurerm_resource_group.main.name
  kind                          = "OpenAI"
  sku_name                      = "S0"
  custom_subdomain_name         = "oai-${local.base}-${local.suffix}"
  local_auth_enabled            = true # API key used by the app today; switch to managed identity (roadmap)
  public_network_access_enabled = true
  tags                          = local.tags
}

resource "azurerm_cognitive_deployment" "chat" {
  name                 = var.chat_model.name
  cognitive_account_id = azurerm_cognitive_account.openai.id
  model {
    format  = "OpenAI"
    name    = var.chat_model.name
    version = var.chat_model.version
  }
  sku {
    name     = "Standard"
    capacity = var.chat_model.capacity
  }
}

resource "azurerm_cognitive_deployment" "embedding" {
  name                 = var.embedding_model.name
  cognitive_account_id = azurerm_cognitive_account.openai.id
  model {
    format  = "OpenAI"
    name    = var.embedding_model.name
    version = var.embedding_model.version
  }
  sku {
    name     = "Standard"
    capacity = var.embedding_model.capacity
  }
  depends_on = [azurerm_cognitive_deployment.chat]
}

resource "azurerm_role_assignment" "openai_user_app" {
  scope                = azurerm_cognitive_account.openai.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}

resource "azurerm_monitor_diagnostic_setting" "openai" {
  name                       = "diag-openai"
  target_resource_id         = azurerm_cognitive_account.openai.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  enabled_log {
    category = "Audit"
  }
  enabled_log {
    category = "RequestResponse"
  }
  metric {
    category = "AllMetrics"
  }
}

# ----------------------------------------------------------------------------- Azure AI Search
resource "azurerm_search_service" "main" {
  name                = "srch-${local.base}-${local.suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = var.search_sku
  replica_count       = 1
  partition_count     = 1
  semantic_search_sku = var.search_sku == "free" ? null : "free"
  tags                = local.tags
}

# ----------------------------------------------------------------------------- PostgreSQL
resource "azurerm_postgresql_flexible_server" "main" {
  name                          = "psql-${local.base}-${local.suffix}"
  location                      = azurerm_resource_group.main.location
  resource_group_name           = azurerm_resource_group.main.name
  version                       = "16"
  sku_name                      = var.postgres_sku
  storage_mb                    = var.postgres_storage_mb
  administrator_login           = "cicadmin"
  administrator_password        = random_password.postgres_admin.result
  backup_retention_days         = var.environment == "prod" ? 35 : 7
  geo_redundant_backup_enabled  = var.environment == "prod"
  public_network_access_enabled = true
  zone                          = "1"

  dynamic "high_availability" {
    for_each = var.postgres_ha_enabled ? [1] : []
    content {
      mode                      = "ZoneRedundant"
      standby_availability_zone = "2"
    }
  }

  tags = local.tags
}

resource "azurerm_postgresql_flexible_server_database" "app" {
  name      = "cic"
  server_id = azurerm_postgresql_flexible_server.main.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

# Allow Azure services (Container Apps outbound) — replace with VNet integration for prod (see runbook).
resource "azurerm_postgresql_flexible_server_firewall_rule" "azure_services" {
  name             = "allow-azure-services"
  server_id        = azurerm_postgresql_flexible_server.main.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

resource "azurerm_postgresql_flexible_server_firewall_rule" "admins" {
  for_each         = toset(var.allowed_client_ip_ranges)
  name             = "admin-${replace(replace(each.value, ".", "-"), "/", "-")}"
  server_id        = azurerm_postgresql_flexible_server.main.id
  start_ip_address = cidrhost(each.value, 0)
  end_ip_address   = cidrhost(each.value, -1)
}

# ----------------------------------------------------------------------------- secrets
resource "azurerm_key_vault_secret" "database_url" {
  name         = "database-url"
  key_vault_id = azurerm_key_vault.main.id
  value = format(
    "postgresql+psycopg://%s:%s@%s:5432/%s?sslmode=require",
    azurerm_postgresql_flexible_server.main.administrator_login,
    urlencode(random_password.postgres_admin.result),
    azurerm_postgresql_flexible_server.main.fqdn,
    azurerm_postgresql_flexible_server_database.app.name,
  )
  depends_on = [azurerm_role_assignment.kv_admin_deployer]
}

resource "azurerm_key_vault_secret" "openai_key" {
  name         = "azure-openai-api-key"
  key_vault_id = azurerm_key_vault.main.id
  value        = azurerm_cognitive_account.openai.primary_access_key
  depends_on   = [azurerm_role_assignment.kv_admin_deployer]
}

resource "azurerm_key_vault_secret" "search_key" {
  name         = "azure-search-api-key"
  key_vault_id = azurerm_key_vault.main.id
  value        = azurerm_search_service.main.primary_key
  depends_on   = [azurerm_role_assignment.kv_admin_deployer]
}

resource "azurerm_key_vault_secret" "gateway_shared_secret" {
  name         = "gateway-shared-secret"
  key_vault_id = azurerm_key_vault.main.id
  value        = random_password.gateway_shared_secret.result
  depends_on   = [azurerm_role_assignment.kv_admin_deployer]
}

resource "azurerm_key_vault_secret" "gateway_api_key" {
  name         = "gateway-api-key-1"
  key_vault_id = azurerm_key_vault.main.id
  value        = random_password.gateway_api_key.result
  depends_on   = [azurerm_role_assignment.kv_admin_deployer]
}

# ----------------------------------------------------------------------------- Container Apps
resource "azurerm_container_app_environment" "main" {
  name                       = "cae-${local.base}"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  tags                       = local.tags
}

resource "azurerm_container_app" "api" {
  name                         = "ca-${local.base}-api"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app.id]
  }

  secret {
    name                = "database-url"
    key_vault_secret_id = azurerm_key_vault_secret.database_url.versionless_id
    identity            = azurerm_user_assigned_identity.app.id
  }
  secret {
    name                = "openai-key"
    key_vault_secret_id = azurerm_key_vault_secret.openai_key.versionless_id
    identity            = azurerm_user_assigned_identity.app.id
  }
  secret {
    name                = "search-key"
    key_vault_secret_id = azurerm_key_vault_secret.search_key.versionless_id
    identity            = azurerm_user_assigned_identity.app.id
  }
  secret {
    name                = "gateway-shared-secret"
    key_vault_secret_id = azurerm_key_vault_secret.gateway_shared_secret.versionless_id
    identity            = azurerm_user_assigned_identity.app.id
  }

  ingress {
    external_enabled = false # only reachable inside the environment (via the gateway)
    target_port      = 8000
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.api_min_replicas
    max_replicas = var.api_max_replicas

    container {
      name   = "api"
      image  = var.api_image
      cpu    = 1.0
      memory = "2Gi"

      env {
        name  = "CIC_ENVIRONMENT"
        value = var.environment
      }
      env {
        name  = "CIC_LLM_PROVIDER"
        value = "azure_openai"
      }
      env {
        name  = "CIC_RETRIEVER"
        value = "azure_search"
      }
      env {
        name  = "CIC_AZURE_OPENAI_ENDPOINT"
        value = azurerm_cognitive_account.openai.endpoint
      }
      env {
        name  = "CIC_AZURE_OPENAI_CHAT_DEPLOYMENT"
        value = azurerm_cognitive_deployment.chat.name
      }
      env {
        name  = "CIC_AZURE_OPENAI_EMBEDDING_DEPLOYMENT"
        value = azurerm_cognitive_deployment.embedding.name
      }
      env {
        name  = "CIC_AZURE_SEARCH_ENDPOINT"
        value = "https://${azurerm_search_service.main.name}.search.windows.net"
      }
      env {
        name        = "CIC_DATABASE_URL"
        secret_name = "database-url"
      }
      env {
        name        = "CIC_AZURE_OPENAI_API_KEY"
        secret_name = "openai-key"
      }
      env {
        name        = "CIC_AZURE_SEARCH_API_KEY"
        secret_name = "search-key"
      }
      env {
        name        = "CIC_GATEWAY_SHARED_SECRET"
        secret_name = "gateway-shared-secret"
      }

      liveness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"
      }
    }
  }
}

resource "azurerm_container_app" "gateway" {
  name                         = "ca-${local.base}-gateway"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app.id]
  }

  secret {
    name                = "gateway-shared-secret"
    key_vault_secret_id = azurerm_key_vault_secret.gateway_shared_secret.versionless_id
    identity            = azurerm_user_assigned_identity.app.id
  }
  secret {
    name                = "gateway-api-key-1"
    key_vault_secret_id = azurerm_key_vault_secret.gateway_api_key.versionless_id
    identity            = azurerm_user_assigned_identity.app.id
  }

  ingress {
    external_enabled = true
    target_port      = 8080
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.environment == "prod" ? 1 : 0
    max_replicas = 3

    container {
      name   = "gateway"
      image  = var.gateway_image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "Gateway__UpstreamBaseUrl"
        value = "https://${azurerm_container_app.api.ingress[0].fqdn}/"
      }
      env {
        name        = "Gateway__UpstreamSharedSecret"
        secret_name = "gateway-shared-secret"
      }
      env {
        name        = "Gateway__ApiKeys__0"
        secret_name = "gateway-api-key-1"
      }
      env {
        name  = "Gateway__PermitLimit"
        value = var.environment == "prod" ? "120" : "60"
      }

      liveness_probe {
        transport = "HTTP"
        port      = 8080
        path      = "/healthz"
      }
    }
  }
}
