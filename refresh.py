"""FDA/EU public-source monitor. Fail closed on inaccessible sources.

This is a best-effort monitor, NOT a comprehensive feed of all FDA 483s,
warning letters, or guidance documents. The HTTPS sources may restrict bots.
"""
import datetime
import json
import pathlib
import re
import sys
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = pathlib.Path(__file__).resolve().parent
DATA = BASE / "data" / "records.json"
STATUS = BASE / "data" / "refresh_status.json"
NOW = datetime.datetime.now(datetime.timezone.utc)
SOURCES = {
    "FDA warning letters": "https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/warning-letters",
    "FDA guidance": "https://www.fda.gov/drugs/guidances-drugs/newly-added-guidance-documents-drugs",
    "FDA inspection records": "https://www.fda.gov/about-fda/oii-foia-electronic-reading-room/inspectional-records-and-firm-responses",
    "EU GMP Volume 4": "https://health.ec.europa.eu/medicinal-products/eudralex/eudralex-volume-4_en",
}

if not DATA.is_file():
    sys.exit("ERROR: Missing data/records.json. It must be inside the data folder.")
rows = json.loads(DATA.read_text(encoding="utf-8"))
known = {r.get("url", "").split("?")[0].rstrip("/") for r in rows}
report = {"checked_utc": NOW.isoformat(), "sources": {}, "added": [], "limitations": [
    "FDA does not publish all Form 483 documents.",
    "FDA/EU pages can restrict automated access or change structure.",
    "No new items found does not prove no new regulatory publications exist.",
]}

session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; PharmaceuticalRegulatoryMonitor/1.1; public-source-monitor)"})

class SourceBlocked(Exception):
    pass

def html_page(url, expected_host):
    resp = session.get(url, timeout=30, allow_redirects=True)
    final = urlparse(resp.url)
    if final.hostname != expected_host:
        raise SourceBlocked(f"Unexpected redirect from {url} to {resp.url}")
    if "abuse-detection" in resp.url or "apology_objects" in resp.url:
        raise SourceBlocked(f"FDA blocked automated access: {resp.url}")
    if resp.status_code != 200:
        raise SourceBlocked(f"HTTP {resp.status_code}: {resp.url}")
    if "text/html" not in resp.headers.get("Content-Type", "").lower():
        raise SourceBlocked(f"Unexpected content type: {resp.url}")
    soup = BeautifulSoup(resp.text, "html.parser")
    page_text = soup.get_text(" ", strip=True).lower()
    if "abuse-detection" in page_text or "automated requests" in page_text and "blocked" in page_text:
        raise SourceBlocked(f"Anti-bot response instead of regulator data: {resp.url}")
    return soup

def site_links(soup, base):
    for a in soup.select("main a[href], article a[href], .region-content a[href]"):
        title = a.get_text(" ", strip=True)
        link = urljoin(base, a.get("href", "").split("#")[0])
        if title and link.startswith("https://"):
            yield title, link

def iso_from_warning_url(url):
    match = re.search(r"-(0[1-9]|1[0-2])([0-3]\d)(20\d\d)(?:$|[/?#])", url)
    if not match:
        return ""
    try:
        return datetime.date(int(match[3]), int(match[1]), int(match[2])).isoformat()
    except ValueError:
        return ""

def add(item):
    url = item["url"].split("?")[0].rstrip("/")
    if url not in known:
        known.add(url)
        rows.append(item)
        report["added"].append({"type": item["type"], "title": item["title"], "url": item["url"]})

def warning_letters():
    base = SOURCES["FDA warning letters"]
    # A listing can vary by pagination and is not a full historical feed.
    soup = html_page(base, "www.fda.gov")
    candidates = 0
    for title, url in site_links(soup, base):
        if "/warning-letters/" not in urlparse(url).path:
            continue
        date = iso_from_warning_url(url)
        if not date or date < "2024-01-01" or date > NOW.date().isoformat():
            continue
        if url.rstrip("/") in known:
            continue
        candidates += 1
        # Verify on the specific letter that it concerns India and drug CGMP.
        detail = html_page(url, "www.fda.gov")
        body = detail.get_text(" ", strip=True)
        if not re.search(r"\bIndia\b", body, re.I):
            continue
        if not re.search(r"\b(drug manufacturing|active pharmaceutical ingredients|CGMP|current good manufacturing practice)\b", body, re.I):
            continue
        company = title.split(" - ")[0].strip()
        add({"type": "Warning Letter", "regulator": "USFDA", "company": company,
             "title": title, "date": date, "status": "Issued", "url": url,
             "source": "FDA warning letter page (official source)", "country": "India"})
    return candidates

def guidelines():
    # Do not automatically label undated/draft/final source links as verified.
    soup = html_page(SOURCES["FDA guidance"], "www.fda.gov")
    text = soup.get_text(" ", strip=True).lower()
    if "guidance" not in text:
        raise SourceBlocked("FDA guidance page did not contain expected content")
    return 0  # Discovery-only health check; requires a structured verified importer.

def inspections():
    # A reading-room landing page is NOT a complete 483 feed.
    soup = html_page(SOURCES["FDA inspection records"], "www.fda.gov")
    if not soup.find("main"):
        raise SourceBlocked("FDA reading room structure changed")
    return 0  # Prevent unverified 483s being inserted.

def eu_gmp():
    soup = html_page(SOURCES["EU GMP Volume 4"], "health.ec.europa.eu")
    text = soup.get_text(" ", strip=True).lower()
    if "manufacturing practice" not in text and "eudralex" not in text:
        raise SourceBlocked("EU GMP page missing expected content")
    return 0  # Reference page changes must be reviewed for actual effective dates.

for label, fn in [
    ("FDA warning letters", warning_letters),
    ("FDA guidance", guidelines),
    ("FDA inspection records", inspections),
    ("EU GMP Volume 4", eu_gmp),
]:
    try:
        detected = fn()
        report["sources"][label] = {"status": "reachable", "new_candidates_considered": detected,
                                    "note": "Accessible does not establish comprehensive coverage"}
    except (requests.RequestException, SourceBlocked, ValueError) as exc:
        report["sources"][label] = {"status": "failed", "error": str(exc)[:300]}

DATA.parent.mkdir(parents=True, exist_ok=True)
STATUS.write_text(json.dumps(report, indent=2), encoding="utf-8")
failures = [label for label, result in report["sources"].items() if result["status"] == "failed"]
print(json.dumps({"total_records": len(rows), "new_records": len(report["added"]),
                  "failed_sources": failures, "source_status": report["sources"]}, indent=2))
if failures:
    # Do not overwrite known-good data or publish a misleading green success.
    print("ERROR: One or more regulator sources could not be checked. Existing records preserved.", file=sys.stderr)
    sys.exit(1)
rows.sort(key=lambda r: r.get("date", ""), reverse=True)
DATA.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
