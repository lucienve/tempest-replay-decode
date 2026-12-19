# Project Context

## Overview

Tempest Weather Replay Decoder provides station owners with a simple way to
export their 2026 Tempest Replay summary (`https://replay.tempestwx.com/...`) as
a ZIP archive of `replay.json`, `summary.csv`, and `monthly_temperature.csv`,
after previewing and confirming the station details in the browser.

## Verified Upstream Behavior

- `replay.tempestwx.com` serves a ~5 KB static HTML page from S3/CloudFront
  with no CORS headers, requiring a server-side fetcher.
- The payload is embedded in `<script id="replay-data">` either as raw JSON or
  Base64-encoded UTF-8 JSON (`data-enc="b64-1"`).
- `station.name` is frequently `null` in public Replay payloads; `replay.js`
  falls back to `station.location.place`.
- Replay hex tokens are random UUIDv4 identifiers retrieved via authenticated
  `tempestwx.com` sessions and cannot be derived from public station IDs.

## Architectural Decisions

- **Backend stack:** Python 3.14, Flask, Gunicorn, and `httpx`, managed by `uv`.
  Chosen over PHP for simpler Cloud Run containerization and standard-library
  CSV/ZIP/HTML support.
- **Stateless design:** No database, cache, or URL/token logging. Both
  `/api/preview` and `/api/download` accept JSON `{"url": "..."}` and re-fetch
  the small static page on demand.
- **Security guardrails:** Strict allowlist and URL canonicalization to
  `https://replay.tempestwx.com/<year>/r/<token>` (stripping tracking query
  params and fragments), `follow_redirects=False`, `trust_env=False`, 256 KB
  streaming byte limit, 16 KB request cap, non-numeric CSV formula
  neutralization (preserving negative temperatures), `textContent`-only DOM
  rendering, and `nosniff`/`no-referrer` response headers.
- **Infrastructure:** Google Cloud Run (`us-east1`, project
  `tempest-replay-decode`) managed via [terraform/](../terraform/) with remote
  GCS state (`tempest-replay-decode-terraform-state`), `hashicorp/google`
  `~> 7.0` (`v7.46.2`), dedicated zero-role runtime service account, local
  Docker builds, service- and revision-level `max_instance_count = 3`,
  `min_instance_count = 0`, `cpu_idle = true`, and `deletion_protection = false`
  for clean teardown.
- **Dependency updates:** [.github/dependabot.yml](../.github/dependabot.yml)
  monitors [terraform/](../terraform/) weekly for Terraform provider updates,
  using the `chore(terraform)` commit-message prefix.
- **Documentation split:** End-user usage lives in [README.md](../README.md),
  and developer/deployment instructions (including the one-time
  `cloudresourcemanager.googleapis.com` bootstrap prerequisite) live in
  [INSTALL.md](../INSTALL.md).

## Implementation Status

- **Phase 1 (Complete):** Implemented [tempest_replay/](../tempest_replay/),
  [tests/](../tests/), [Dockerfile](../Dockerfile), and
  [terraform/](../terraform/), verified with the full lint, type-check, test,
  and Terraform validation suite.
- **Phase 2 (Complete):** Built and pushed `:v1` container image via local
  Docker, applied Terraform configuration to deploy Cloud Run
  (`https://tempest-replay-decode-kifqhcigqq-ue.a.run.app`), verified live
  endpoints end-to-end, and applied `max_instance_count = 3` and
  `cpu_idle = true`.
