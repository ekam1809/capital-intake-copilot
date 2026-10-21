environment      = "dev"
location         = "canadacentral"
openai_location  = "canadaeast"
search_sku       = "basic"
postgres_sku     = "B_Standard_B1ms"
api_min_replicas = 0
api_max_replicas = 1
chat_model       = { name = "gpt-4o-mini", version = "2024-07-18", capacity = 10 }
tags             = { cost_center = "capital-planning-dev", data_classification = "synthetic" }
