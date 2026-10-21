environment         = "prod"
location            = "canadacentral"
openai_location     = "canadaeast"
search_sku          = "standard"
postgres_sku        = "GP_Standard_D2ds_v5"
postgres_storage_mb = 65536
postgres_ha_enabled = true
api_min_replicas    = 1
api_max_replicas    = 5
log_retention_days  = 90
chat_model          = { name = "gpt-4o-mini", version = "2024-07-18", capacity = 50 }
embedding_model     = { name = "text-embedding-3-small", version = "1", capacity = 50 }
tags                = { cost_center = "capital-planning", data_classification = "confidential" }
