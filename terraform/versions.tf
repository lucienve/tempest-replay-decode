terraform {
  required_version = ">= 1.7"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }

  backend "gcs" {
    bucket = "tempest-replay-decode-terraform-state"
    prefix = "terraform/state"
  }
}
