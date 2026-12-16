# Tempest Weather Replay Decoder

Export your **2026 Tempest Weather Replay** summary as clean CSV and JSON
files ready for Excel, Google Sheets, or personal archiving.

**Live Web App:** https://tempest-replay-decode-kifqhcigqq-ue.a.run.app

## How to Use

1. **Find your 2026 Tempest Replay link** (`https://replay.tempestwx.com/2026/r/...`):
   - Open your Tempest Replay email, tap Replay in the Tempest mobile app, or
     click the Replay banner on your `tempestwx.com` station page and copy the
     URL from your browser's address bar.
   - *Note:* Standard station page URLs (`https://tempestwx.com/station/...`)
     do not expose your Replay link publicly, so be sure to copy the
     `replay.tempestwx.com` link itself.
2. **Preview your station data:**
   - Paste your Replay URL into the web app and click **Preview Station Data**.
3. **Confirm and download:**
   - Verify your station name/location, reporting period, and units in the
     on-screen preview. (Tempest often omits custom station names on public
     Replay pages and displays your town/city instead.)
   - Click **Download ZIP (JSON + CSVs)** to save your archive.

## What You Get

Each downloaded ZIP (`tempest-replay-2026-<station>.zip`) contains:

- `summary.csv`: A tidy, spreadsheet-friendly table (`section, metric, value,
  unit, date_start, date_end, notes`) covering station details, weather
  thresholds, temperature extremes and streaks, rainfall, lightning, growing
  season freeze dates, and sunshine totals.
- `monthly_temperature.csv`: Monthly average high, low, and mean temperatures
  for January through November (included whenever monthly data is present).
- `replay.json`: The complete, pretty-printed raw JSON payload extracted from
  your Replay page.

All numbers keep the exact units provided by your Tempest Replay (`°F`/`in` or
`°C`/`mm`, `kWh/m²`).

## Privacy

This tool is completely stateless. Your Replay URL and weather summary are
fetched on demand to build your preview or ZIP download and are never stored,
cached, or logged by the application.

## Self-Hosting & Development

Want to run the decoder locally or deploy your own copy to Google Cloud Run?
See [INSTALL.md](./INSTALL.md) for setup, testing, Terraform deployment, and
teardown instructions. Sample station fixtures are in [samples/](./samples/),
and the project is licensed under [LICENSE](./LICENSE).
