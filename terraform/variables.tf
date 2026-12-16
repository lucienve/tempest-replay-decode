variable "project_id" {
  type        = string
  description = "Google Cloud project ID hosting the Tempest Replay Decoder resources."
  default     = "tempest-replay-decode"
}

variable "region" {
  type        = string
  description = "Google Cloud region for Artifact Registry and Cloud Run."
  default     = "us-east1"
}

variable "service_name" {
  type        = string
  description = "Base name used for the Cloud Run service, Artifact Registry repo, and runtime service account."
  default     = "tempest-replay-decode"
}

variable "container_image" {
  type        = string
  description = "Full Artifact Registry container image URI (including tag) deployed to Cloud Run."
}
