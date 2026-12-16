# Installation & Deployment Guide

This guide covers local development, testing, and deploying Tempest Weather
Replay Decoder to Google Cloud Run using Terraform and local Docker. For
end-user usage instructions, see [README.md](./README.md).

## Local Development

Install Python dependencies with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
```

Run the Flask development server:

```bash
uv run flask --app tempest_replay.app:create_app run --debug
```

Or run under Gunicorn:

```bash
uv run gunicorn --bind 127.0.0.1:8080 --workers 1 --threads 8 \
  'tempest_replay.app:create_app()'
```

Sample station fixtures used by the test suite live in
[samples/](./samples/).

## Verification

Run the full lint, type-check, unit test, and Terraform validation suite:

```bash
uv run pre-commit run --all-files
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run pylint tempest_replay tests
uv run mypy tempest_replay tests
uv run pyright tempest_replay tests
terraform fmt -check -diff -recursive
terraform -chdir=terraform validate
```

## Deployment (Google Cloud Run + Terraform)

Infrastructure is defined in [terraform/](./terraform/) targeting GCP project
`tempest-replay-decode`, region `us-east1`, and remote GCS state in
`tempest-replay-decode-terraform-state`.

### One-Time GCP Project Bootstrap

Brand-new Google Cloud projects do not enable the Cloud Resource Manager API by
default. Because [terraform/providers.tf](./terraform/providers.tf) bills API
quota to `var.project_id` (`user_project_override = true`), enable
`cloudresourcemanager.googleapis.com` once before running `terraform apply` so
`google_project_service` can manage the remaining project APIs:

```bash
gcloud services enable cloudresourcemanager.googleapis.com \
  --project=tempest-replay-decode --quiet
```

### Build & Apply Steps

1. Copy the example variables file:

   ```bash
   cp terraform/terraform.tfvars.example terraform/terraform.tfvars
   ```

2. Initialize Terraform with the GCS backend:

   ```bash
   terraform -chdir=terraform init -reconfigure
   ```

3. Enable required APIs and create the Artifact Registry repository first:

   ```bash
   terraform -chdir=terraform apply \
     -target=google_project_service.apis \
     -target=google_artifact_registry_repository.app
   ```

4. Build and push the container image using local Docker:

   ```bash
   gcloud auth configure-docker us-east1-docker.pkg.dev --quiet
   docker build -t \
     us-east1-docker.pkg.dev/tempest-replay-decode/tempest-replay-decode/tempest-replay-decode:v1 \
     .
   docker push \
     us-east1-docker.pkg.dev/tempest-replay-decode/tempest-replay-decode/tempest-replay-decode:v1
   ```

5. Deploy the Cloud Run service and public invoker IAM binding:

   ```bash
   terraform -chdir=terraform apply
   ```

## Teardown

When retiring the service, destroy the Terraform-managed resources:

```bash
terraform -chdir=terraform destroy
```

Because `tempest-replay-decode` is a dedicated project, deleting the GCP project
afterwards also cleans up the external GCS state bucket and Cloud Logging
records.
