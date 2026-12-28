# Pharma Quality Regulatory Intelligence Dashboard

Automated tracker for:
- **USFDA Form 483s** for Indian pharmaceutical facilities (direct PDF links)
- **USFDA Warning Letters** for Indian pharmaceutical facilities
- **Quality-only guidelines** (GMP/CGMP, CMC, QMS, stability, validation, impurities/nitrosamines, data integrity, sterile/aseptic, GDP/GSDP, Schedule M, EudraLex Volume 4, ICH Q-series) from:
  - **India** — CDSCO, MoHFW / PIB Press Releases RSS, e-Gazette PDFs
  - **USFDA** — Federal Register Open Data API (guaranteed official PDF links) + FDA Drugs RSS
  - **TGA (Australia)** — Official Guidance, International Scientific Guidelines, Consultations & Legislation RSS feeds
  - **Health Canada** — Official Drug Products, Prescription Drugs, Compliance & Enforcement, and Electronic Submissions RSS feeds
  - **EU GMP** — EMA official RSS feeds (regulatory/procedural, scientific, consultations, inspections, what's new), EC Public Health RSS feeds, and EudraLex Volume 4 PDF scan

Non-quality items (clinical/GCP, pharmacovigilance-only, bioequivalence-only, advertising, user fees, food, tobacco, medical-device-only notices, meetings/webinars, drug approvals, shortages, recalls, and funding announcements) are excluded automatically.

## How auto-update works
[`.github/workflows/update.yml`](.github/workflows/update.yml) is scheduled **every hour** (at `:17` UTC) — note that GitHub Actions cron queues on public repos can throttle/delay scheduled runs by several hours — and supports manual **Run workflow** triggers:
1. Runs `python refresh.py` to check all configured official feeds/APIs and resolve direct PDF links (`pdf_url`) whenever published.
2. Persists newly discovered records into `data/records.json` and per-source health diagnostics into `data/refresh_status.json`.
3. Rebuilds the self-contained dashboard `index.html` via `python build.py`.
4. Commits updated files back to `main` (only when changed) and deploys to GitHub Pages (exposing `index.html`, `data/records.json`, and `data/refresh_status.json`).

## Local usage
```bash
pip install -r requirements.txt
python refresh.py
python build.py
```
Open `index.html` in any browser. It works offline with search, filters, `Direct PDF only` filtering, clickable KPI cards, CSV export, and per-source monitoring status.

## Optional: unblocked USFDA Warning Letter API sync
`www.fda.gov` periodically refuses automated cloud requests with an anti-bot apology page (`abuse-detection-apology.html`). This monitor **never bypasses** anti-bot checks — it reports blocked sources honestly in `data/refresh_status.json`.

To enable official, unblocked USFDA Warning Letter monitoring for Indian pharma facilities:
1. Register for free API credentials at the [FDA Data Dashboard API](https://datadashboard.fda.gov/oii/api/index.htm).
2. Add two GitHub Repository Secrets under **Settings → Secrets and variables → Actions**:
   - `FDA_DDAPI_USER` — your registered email address
   - `FDA_DDAPI_KEY` — your FDA-issued API key

## Source limitations & compliance notes
- **No guaranteed complete 483 feed**: FDA publishes only a subset of issued Form 483s in the OII FOIA Electronic Reading Room.
- **USFDA Guidance PDFs**: The Federal Register Open Data API supplies official GovInfo PDF links directly without anti-bot blocks.
- **India PIB RSS & CDSCO reachability**: `pib.gov.in` currently returns HTTP 403 to GitHub Actions runners (reported honestly as `blocked`), and `cdsco.gov.in` frequently times out from non-Indian runner IPs; any blocks or timeouts are isolated per source without overwriting existing records.
- **TGA holiday window**: TGA occasionally disconnects systems during year-end closures; temporary errors are retried politely and isolated per source.
- **GitHub Actions cron latency**: GitHub's shared scheduler may run hourly `cron: '17 * * * *'` triggers every 6–9 hours during high load. Use **Actions → Run workflow** for an immediate refresh.
- **PDF availability**: `pdf_url` is populated only when a verified official HTTPS PDF link is found. Warning Letters are typically published as official FDA HTML pages (labeled **Official letter ↗** when no standalone PDF exists).
- Not a validated GxP application. Always verify source PDFs directly with the issuing regulator before regulatory reliance.
