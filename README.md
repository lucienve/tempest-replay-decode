# Tempest Weather Replay Decoder

A stateless web application that lets Tempest weather station owners paste
their 2026 Tempest Replay URL (`https://replay.tempestwx.com/2026/r/...`),
preview and confirm their station details in the browser, and download a ZIP
archive containing:

- `replay.json`: Pretty-printed lossless decoded JSON payload.
- `summary.csv`: Tall/tidy table (`section, metric, value, unit, date_start,
  date_end, notes`) of station metadata, threshold definitions, and summary
  cards.
- `monthly_temperature.csv`: Monthly temperature averages (`month, avg_high,
  avg_low, avg, days, unit`) when present.

Units are preserved exactly as provided by Tempest (`°F`/`in` or `°C`/`mm`,
`kWh/m²`).

## Local Development

Install dependencies with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
```

Run the development server:

```bash
uv run flask --app tempest_replay.app:create_app run --debug
```

Or run under Gunicorn:

```bash
uv run gunicorn --bind 127.0.0.1:8080 --workers 1 --threads 8 \
  'tempest_replay.app:create_app()'
```

Sample fixtures from a real station are stored in [samples/](./samples/).

## Verification

Run the full verification suite:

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

Infrastructure is defined in [terraform/](./terraform/) using project
`tempest-replay-decode`, region `us-east1`, and remote GCS state in
`tempest-replay-decode-terraform-state`.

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

When retiring the temporary service, destroy the Terraform-managed resources:

```bash
terraform -chdir=terraform destroy
```

Because `tempest-replay-decode` is a dedicated project, deleting the GCP project
afterwards also cleans up the external GCS state bucket and Cloud Logging
records.
