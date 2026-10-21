variable "subscription_id" {
  description = "Azure subscription id (or set ARM_SUBSCRIPTION_ID)."
  type        = string
  default     = null
}

variable "environment" {
  description = "Deployment environment: dev, test or prod."
  type        = string
  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "environment must be dev, test or prod."
  }
}

variable "location" {
  description = "Azure region for most resources."
  type        = string
  default     = "canadacentral"
}

variable "openai_location" {
  description = "Region for Azure OpenAI (model availability differs by region)."
  type        = string
  default     = "canadaeast"
}

variable "name_prefix" {
  description = "Short prefix for resource names."
  type        = string
  default     = "cic"
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}

variable "chat_model" {
  description = "Azure OpenAI chat model deployment."
  type = object({
    name     = string
    version  = string
    capacity = number
  })
  default = { name = "gpt-4o-mini", version = "2024-07-18", capacity = 10 }
}

variable "embedding_model" {
  description = "Azure OpenAI embedding model deployment."
  type = object({
    name     = string
    version  = string
    capacity = number
  })
  default = { name = "text-embedding-3-small", version = "1", capacity = 10 }
}

variable "search_sku" {
  description = "Azure AI Search SKU (basic is enough for dev/test)."
  type        = string
  default     = "basic"
}

variable "postgres_sku" {
  description = "PostgreSQL Flexible Server SKU."
  type        = string
  default     = "B_Standard_B1ms"
}

variable "postgres_storage_mb" {
  type    = number
  default = 32768
}

variable "postgres_ha_enabled" {
  description = "Zone-redundant high availability (prod)."
  type        = bool
  default     = false
}

variable "api_image" {
  description = "Container image for the Python API."
  type        = string
  default     = "ghcr.io/REPLACE-OWNER/capital-intake-copilot-api:latest"
}

variable "gateway_image" {
  description = "Container image for the .NET gateway."
  type        = string
  default     = "ghcr.io/REPLACE-OWNER/capital-intake-copilot-gateway:latest"
}

variable "api_min_replicas" {
  type    = number
  default = 0
}

variable "api_max_replicas" {
  type    = number
  default = 2
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "allowed_client_ip_ranges" {
  description = "CIDR ranges allowed to reach Postgres directly (admin access). Leave empty for none."
  type        = list(string)
  default     = []
}
