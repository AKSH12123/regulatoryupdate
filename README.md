# Pharma regulatory intelligence dashboard | India / USA / EU

This is a **deployable starter dashboard**, not a complete historical census. Includes 22 India-linked FDA drug warning letters, 18 publicly available Indian pharma Form FDA 483 documents, and 15 FDA/EU guidance references verified against official source pages as of 17 December 2026. This is a substantial expanded collection, but still not a complete census of public records or regulatory actions. Counts refer to loaded records, **not all regulatory actions**.

## Open locally
Open `index.html` in a modern browser. It is self-contained and works offline, with search, filters, CSV export and source links.

## Enable daily automatic refresh
1. Create a **public GitHub repository** and upload the **contents of this folder** to its default branch.
2. Under **Settings > Actions > General**, allow GitHub Actions write access to repository contents, or set workflow permissions to read/write as appropriate for your organization.
3. Under **Actions**, run **Regulatory data refresh > Run workflow** once; ensure it succeeds.
4. Under **Settings > Pages**, choose **Deploy from a branch**, select the default branch and root `/`. Your live site is then updated from `index.html` on subsequent successful scheduled commits.
5. Inspect `data/refresh_status.json` and the Actions logs following each run. Date/status fields marked unclear need manual review. GitHub scheduled workflows are not guaranteed instant and may sometimes be delayed or disabled due to repo inactivity.

Requirements for local refresh: `pip install -r requirements.txt && python refresh.py && python build.py`.

## Important scope and controls
- There is **no guaranteed comprehensive near-real-time public source of all actual individual Indian Form FDA 483s**. FDA's annual observation spreadsheets are aggregated, incomplete, and are *not* company-level 483 documents. This project makes no claim of full coverage. Add additional authenticated, document-backed 483 metadata to `data/records.json` in the same JSON schema, then `python build.py`.
- The collector tries FDA warning-letter listings, a recently added FDA guidance list, EU GMP Volume 4, and the FDA reading room. It is a **best-effort discovery mechanism**, and web layouts, pagination, anti-bot filtering, or missed publications can create gaps. It does **not** automatically detect all new 483s or all FDA/EU draft guideline consultations. Validate each entry with the official regulator and reconcile sources periodically.
- Some guidance rows have missing dates or statuses specifically to avoid mislabeling. EU catalogue rows are not automatically classified as new publications. **A consultation closing date is not an effective date**.
- Deduplication is by URL. If multiple URLs document the same action, manually reconcile. For company-level completeness, use verified FEI IDs, official FOIA responses, and documented site identity matching.
- Scope defaults to records published/issued since 2024 where dates were available; rows within the EU reference catalogue can be older and are intentionally marked as reference listings.
- This is a public source-reference tool, not a validated GxP application. For GxP operations, implement review/approval, audit trail, access controls, source verification, retention and change control.

## Sources
- https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/warning-letters
- https://www.fda.gov/about-fda/oii-foia-electronic-reading-room/data-sets
- https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/inspection-references/inspection-observations
- https://www.fda.gov/regulatory-information/search-fda-guidance-documents
- https://health.ec.europa.eu/medicinal-products/eudralex/eudralex-volume-4_en
- https://health.ec.europa.eu/consultations

## Expanded source validation (December 2026)
The 18 Form 483 rows link directly to FDA media PDFs, including Cipla Goa, Glenmark Pithampur, Sun Pharma Halol, Aurobindo Bachupally, Ritsa Pharma, Dr. Reddy's Bachupally, Wanbury, and Shilpa Medicare. Their `date` field is the form issue date, not online publication. 22 India-site drug warning letters are linked to FDA issuing pages. Several guidance dates represent the source page's `Content current as of` date; **these may differ from the original guidance issue date**. The EU reference and retention sample guidance uses its applicability date. Do not compare unlike date semantics without review.
