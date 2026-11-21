# Free hosting of the API: one Linux App Service plan on the F1 tier and one web
# app. The language-model key is NOT managed here (it is set with
# `az webapp config appsettings set` so the Terraform state never holds it).
# State stays local (terraform.tfstate, ignored by git).

terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

variable "subscription_id" {
  description = "Azure subscription to use"
  type        = string
}

variable "name" {
  description = "Globally unique name of the web app (becomes <name>.azurewebsites.net)"
  type        = string
  default     = "marine-forecast-verification"
}

variable "location" {
  description = "Azure region. Free Linux plans can be limited per region; use another European region if F1 is refused."
  type        = string
  default     = "westeurope"
}

variable "site_url" {
  description = "The published site, where the API reads its data"
  type        = string
  default     = "https://eigenreza.github.io/marine-forecast-verification"
}

resource "azurerm_resource_group" "api" {
  name     = "${var.name}-rg"
  location = var.location
}

resource "azurerm_service_plan" "api" {
  name                = "${var.name}-plan"
  resource_group_name = azurerm_resource_group.api.name
  location            = azurerm_resource_group.api.location
  os_type             = "Linux"
  sku_name            = "F1" # free: 60 CPU minutes a day, 1 GB memory, no always-on
}

resource "azurerm_linux_web_app" "api" {
  name                = var.name
  resource_group_name = azurerm_resource_group.api.name
  location            = azurerm_service_plan.api.location
  service_plan_id     = azurerm_service_plan.api.id
  https_only          = true

  site_config {
    always_on                         = false # not available on F1
    app_command_line                  = "python -m uvicorn mfv.api.app:app --host 0.0.0.0 --port 8000"
    health_check_path                 = "/health"
    health_check_eviction_time_in_min = 10
    application_stack {
      python_version = "3.12"
    }
    cors {
      allowed_origins = ["https://eigenreza.github.io"]
    }
  }

  app_settings = {
    SCM_DO_BUILD_DURING_DEPLOYMENT = "true"
    WEBSITES_PORT                  = "8000"
    MFV_DATA_URL                   = var.site_url
    MFV_ALLOWED_ORIGINS            = "https://eigenreza.github.io"
    MFV_API_CACHE                  = "/tmp/mfv-api-cache"
  }

  lifecycle {
    # The language-model key is added outside Terraform.
    ignore_changes = [app_settings["LLM_API_KEY"]]
  }
}

output "api_url" {
  value = "https://${azurerm_linux_web_app.api.default_hostname}"
}
