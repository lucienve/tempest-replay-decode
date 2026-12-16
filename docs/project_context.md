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
  GCS state (`tempest-replay-decode-terraform-state`), dedicated zero-role
  runtime service account, local Docker builds, and `deletion_protection =
  false` for clean teardown.

## Implementation Status

- **Phase 1 (Complete locally):** Implemented [tempest_replay/](../tempest_replay/),
  [tests/](../tests/), [Dockerfile](../Dockerfile), and
  [terraform/](../terraform/), verified with the full lint, type-check, test,
  and Terraform validation suite.
- **Phase 2 (Pending):** Initialize GCS backend, build/push container image via
  local Docker, and apply Terraform configuration to deploy to Cloud Run.
