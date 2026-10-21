# Remote state (create once per environment; names are examples)
resource_group_name  = "rg-cic-tfstate"
storage_account_name = "REPLACE-tfstate-account"
container_name       = "tfstate"
key                  = "cic-dev.tfstate"
