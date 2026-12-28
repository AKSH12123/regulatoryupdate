"""Monitor pharmaceutical regulatory updates across India, USFDA, TGA, Health Canada, and EU GMP.

Scope:
- USFDA Form 483 PDFs for Indian pharmaceutical facilities
- USFDA Warning Letters for Indian pharmaceutical facilities
- Quality-related guidelines ONLY (GMP/CGMP, CMC, QMS, stability, validation,
  impurities/nitrosamines, analytical/QC, sterile/aseptic, data integrity, GDP/GSDP,
  Schedule M, EudraLex Vol 4, ICH Q-series) from:
    * India (CDSCO, MoHFW / PIB / e-Gazette)
    * USFDA (Federal Register Open Data API + FDA Drugs RSS)
    * TGA (Australia official RSS feeds)
    * Health Canada (official Drug Products & Compliance RSS feeds)
    * EU GMP (EMA official RSS feeds + EC Public Health RSS & EudraLex Vol 4)

Safety & honesty guarantees:
- Strictly HTTPS with per-source host allowlists; no unapproved redirects.
- Honest User-Agent; never bypasses anti-bot/abuse-detection/CAPTCHA checks.
- Per-source isolation: one blocked or unavailable source never stops other sources
  or overwrites existing records.
- Never fabricates PDF links: `pdf_url` is set only when a real official PDF URL is verified
  from the feed, API response, or official document page.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any

import requests
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parent
RECORDS_PATH = ROOT / 'data' / 'records.json'
STATUS_PATH = ROOT / 'data' / 'refresh_status.json'

DATE_MIN = dt.date(2024, 1, 1)
TIMEOUT = 22
MAX_REDIRECTS = 6
MAX_PDF_LOOKUPS_PER_SOURCE = 15
MAX_PDF_LOOKUPS_PER_FEED = 8
MAX_PDF_LOOKUPS_PER_GROUP = 35
POLITE_DELAY_SECONDS = 0.45
MAX_RETRIES = 2

USER_AGENT = (
    'PharmaQualityRegulatoryMonitor/3.0 '
    '(public official feeds; rate-limited; +https://github.com/AKSH12123/regulatoryupdate)'
)

# Official endpoints
FDA_483_RSS = 'https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/ora-foia-electronic-reading-room/rss.xml'
FDA_DRUGS_RSS = 'https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/drugs/rss.xml'
FDA_WARNING_LETTERS_PAGE = (
    'https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/'
    'compliance-actions-and-activities/warning-letters'
)
FDA_DDAPI_BASE = 'https://api-datadashboard.fda.gov/v1'
FEDERAL_REGISTER_API = 'https://www.federalregister.gov/api/v1/documents.json'

TGA_FEEDS = [
    ('guidance', 'https://www.tga.gov.au/feeds/guidance.xml'),
    ('international-scientific-guidelines', 'https://www.tga.gov.au/feeds/resource/international-scientific-guidelines.xml'),
    ('consultations', 'https://www.tga.gov.au/feeds/consultation.xml'),
    ('legislation', 'https://www.tga.gov.au/feeds/legislation.xml'),
]

HEALTH_CANADA_FEEDS = [
    ('drug-products', 'https://www.canada.ca/content/dam/hc-sc/migration/hc-sc/rss/dhp-mps/prod-eng.xml'),
    ('prescription-drugs', 'https://www.canada.ca/content/dam/hc-sc/migration/hc-sc/rss/dhp-mps/drugs-drogues-eng.xml'),
    ('compliance-enforcement', 'https://www.canada.ca/content/dam/hc-sc/migration/hc-sc/rss/dhp-mps/compli-conform-eng.xml'),
    ('electronic-submissions', 'https://www.canada.ca/content/dam/hc-sc/migration/hc-sc/rss/dhp-mps/electronic-submissions-eng.xml'),
]

EU_FEEDS = [
    ('ema-reg-proc', 'https://www.ema.europa.eu/en/regulatory-and-procedural-guideline.xml'),
    ('ema-scientific', 'https://www.ema.europa.eu/en/scientific-guidelines.xml'),
    ('ema-consultations', 'https://www.ema.europa.eu/en/public-consultations.xml'),
    ('ema-inspections', 'https://www.ema.europa.eu/en/inspections.xml'),
    ('ema-whats-new', 'https://www.ema.europa.eu/en/whats-new.xml'),
    ('ec-health-updates', 'https://health.ec.europa.eu/node/2/rss_en'),
    ('ec-health-publications', 'https://health.ec.europa.eu/node/3/rss_en'),
]
EU_VOL4_PAGE = 'https://health.ec.europa.eu/medicinal-products/eudralex/eudralex-volume-4_en'

PIB_RSS = 'https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3'
CDSCO_PAGES = [
    ('gazette', 'https://cdsco.gov.in/opencms/opencms/en/Notifications/Gazette-Notifications/'),
    ('public-notices', 'https://cdsco.gov.in/opencms/opencms/en/Notifications/Public-Notices/'),
    ('circulars', 'https://cdsco.gov.in/opencms/opencms/en/Notifications/Circulars/'),
]

# Strict HTTPS host allowlists per source group
HOSTS_FDA = {'www.fda.gov', 'fda.gov'}
HOSTS_FDA_DDAPI = {'api-datadashboard.fda.gov'}
HOSTS_FDA_DASHBOARD_LINKS = {'datadashboard.fda.gov', 'api-datadashboard.fda.gov', 'www.fda.gov', 'fda.gov'}
HOSTS_FR = {'www.federalregister.gov', 'federalregister.gov', 'www.govinfo.gov', 'govinfo.gov'}
HOSTS_TGA = {'www.tga.gov.au', 'tga.gov.au', 'www.legislation.gov.au', 'legislation.gov.au'}
HOSTS_HC = {'www.canada.ca', 'canada.ca', 'publications.gc.ca', 'health-products.canada.ca'}
HOSTS_EU = {'www.ema.europa.eu', 'ema.europa.eu', 'health.ec.europa.eu', 'eur-lex.europa.eu', 'ec.europa.eu'}
HOSTS_INDIA = {
    'pib.gov.in', 'www.pib.gov.in',
    'cdsco.gov.in', 'www.cdsco.gov.in',
    'egazette.gov.in', 'www.egazette.gov.in',
    'mohfw.gov.in', 'www.mohfw.gov.in',
    'ipc.gov.in', 'www.ipc.gov.in',
}

# Form 483 & Warning Letter matchers
INDIA_RE = re.compile(r'\bIndia\b', re.I)
FORM483_RE = re.compile(r'\b(?:form\s*(?:fda\s*)?[- ]?483|record\s*type\s*:?\s*483|483\s*issued)\b', re.I)
PHARMA_FACILITY_RE = re.compile(
    r'\b(pharma(?:ceutical)?s?|human drugs?|drug (?:product|substance|manufactur\w*|test\w*|estab\w*)|'
    r'api manufactur\w*|active pharmaceutical ingredients?|sterile|non[- ]sterile|biologics?|'
    r'contract testing|cder|cber|cgmp|gmp|finished (?:drug|pharmaceutical)s?)\b',
    re.I,
)
NON_PHARMA_WL_RE = re.compile(
    r'\b(tobacco|vapes?|e-cigarettes?|center for tobacco|dietary supplements?|food safety|human foods?|'
    r'infant formula|seafood|juice|dairy|cosmetics?|sunlamps?|medical devices?|veterinary|animal drugs?|'
    r'medicated feeds?|internet pharmacy|unapproved new drug/misbranded \(internet pharmacy\))\b',
    re.I,
)
FDA_MEDIA_PDF_RE = re.compile(r'^https://(?:www\.)?fda\.gov/media/\d+/download(?:\?.*)?$', re.I)

# Strict quality-only guideline classifier
QUALITY_STRONG_RE = re.compile(
    r'\b('
    r'good manufacturing practices?|c?gmp|pharmaceutical quality|quality system|'
    r'quality risk management|quality assurance|quality control|quality agreement|'
    r'quality unit|quality defect|quality metric|quality culture|quality by design|qbd|'
    r'quality management maturity|qmm|'
    r'schedule\s*m|eudralex\s*volume\s*4|pic/s|'
    r'ich\s*q\d+[a-z]?|q8,\s*q9,\s*and\s*q10|q\d+\s*(?:\(r\d+\)|questions and answers)|'
    r'annex\s*(?:1|2a?|2b?|3a?|3b?|6|7|8|9|10|11|12|13|14|15|16|17|18|19|21|22)\b|'
    r'chapter\s*(?:[1-9])\s*[-–:]\s*(?:pharmaceutical|personnel|premise|documentation|production|quality|outsourced|complaints|self)|'
    r'chemistry,?\s*(?:and\s*)?manufacturing(?:\s*,?\s*and\s*controls)?|\bcmc\b|'
    r'stability (?:considerations|testing|data|studies|requirements|guid)|shelf[- ]life|'
    r'nitrosamines?|elemental impurit\w*|impurity specifications?|impurities in|'
    r'extractables|leachables|container[- ]closure|'
    r'process validation|cleaning validation|analytical (?:method|procedure)\s*validation|'
    r'qualification and validation|continued process verification|method transfer|'
    r'aseptic processing|sterile (?:medicinal|drug|product|manufactur\w*|preparations?)|sterili[sz]ation|'
    r'microbial monitoring|environmental monitoring|contamination control|cross[- ]contamination|'
    r'parametric release|real[- ]time release|batch release|qualified person|'
    r'data integrity|computeri[sz]ed systems?|21\s*cfr\s*part\s*11|audit trail|'
    r'reference and retention samples?|retention samples?|reference standards?|'
    r'out[- ]of[- ]specification|\boos\b|out[- ]of[- ]trend|\boot\b|capa\b|'
    r'annual product (?:quality )?review|site master file|'
    r'active pharmaceutical ingredients?|active substances?\s+(?:used as|gmp|starting)|'
    r'biological active substances?|written confirmation.*active substances?|'
    r'starting materials?|excipients?|'
    r'good storage and distribution|good distribution practice|\bgsdp\b|\bgdp\b|'
    r'cold chain|temperature excursion|'
    r'form\s*(?:fda\s*)?[- ]?483|not of standard quality|\bnsq\b|'
    r'drug master file|\bdmf\b|certificate of suitability|\bcep\b|'
    r'dissolution (?:testing|method|specification)|potency (?:assurance|assessment)|'
    r'supac|scale[- ]up and post[- ]?approval changes?|postapproval (?:manufacturing )?changes?|'
    r'pharmacopoei\w*|compendial|pharmacopeia\w*\s+monograph|sterility testing|'
    r'water for injection|\bwfi\b|cleanroom|lyophili[sz]\w*|'
    r'outsourced activit\w*|contract (?:manufacturing|testing)|'
    r'viral safety|adventitious agents?|cell bank|endotoxin|'
    r'drug establishment licen[cs]\w*|part\s*c,?\s*division\s*2|'
    r'gui-(?:0001|0002|0028|0029|0031|0032|0036|0050|0069|0080|0104|0119|0124|0158)|'
    r'therapeutic goods(?:\s+\([^)]+\))*\s+order\s*(?:no\.?\s*)?(?:91|92|93|101|105|108|110)|'
    r'\btgo\s*(?:no\.?\s*)?(?:91|92|93|101|105|108|110)\b'
    r')\b',
    re.I,
)

# Secondary quality terms only accepted together with a pharmaceutical/drug context
QUALITY_CONTEXT_RE = re.compile(
    r'\b(validation|qualification|specifications?|impurit\w*|stability|inspection\w*|'
    r'microbiolog\w*|steril\w*|packaging|labell?ing.*stability|storage|distribution|'
    r'manufacturing|analytical|quality|bioassay|batch|calibration|deviation|'
    r'change control|self[- ]inspection|recall.*quality|warehouse|insanitary|del)\b',
    re.I,
)
PHARMA_CONTEXT_RE = re.compile(
    r'\b(drug|drugs|pharma\w*|medicinal|medicine|medicines|biologic\w*|biologics|'
    r'api\b|active substance|dosage|tablet|capsule|injectable|parenteral|vaccine|'
    r'antibiotic|therapeutic good|dosage form|drugs rules|schedule m|eudralex|cder|cber)\b',
    re.I,
)

# Document-type signal for noisy general feeds (PIB, FR, EC Health, EMA What's New)
DOC_TYPE_RE = re.compile(
    r'\b(guideline|guidance|draft|final|amendment|rules|regulation|directive|'
    r'consultation|concept paper|reflection paper|annex|chapter|q&a|'
    r'questions and answers|standard|order|tgo|circular|public notice|'
    r'notification|g\.s\.r\.|revision|revised|updated|update to|policy|'
    r'notice|manual|handbook|code of gmp|program announcement|request for comments|strategy document)\b',
    re.I,
)

# Explicit exclusions for non-quality guidelines & non-document items
EXCLUDE_NON_QUALITY_RE = re.compile(
    r'\b('
    r'good clinical practice|\bgcp\b|ich\s*e\d+[a-z]?|clinical trial\w*|clinical investigation\w*|'
    r'postmarketing safety report\w*|adverse event\w*|adverse drug reaction\w*|'
    r'pharmacovigilance|\bgvp\b|risk management plan|\brmp\b|periodic safety update|\bpsur\b|'
    r'data quality framework|structured medicinal product data|\bpms\b|\bidmp\b|'
    r'model[- ]informed drug development|\bmidd\b|ich\s*m15|'
    r'statistical approaches to establishing bioequivalence|bioequivalence\b|'
    r'assessing adhesion|transdermal.*adhesion|psychedelic drugs|'
    r'tobacco|e-cigarette|vape|vaping|nicotine|pmta|'
    r'food safety|human food|infant formula|dietary supplements?|pet food|animal feed|medicated feeds?|pesticide\w*|pmrl\d|'
    r'cosmetics?|sunscreens?|sunlamps?|dental|oral health|veterinary\w*|animal drugs?|'
    r'medical device\w*|in[- ]vitro diagnostic|\bivd\b|mdel\b|gui-0016|gui-0064|gui-0079|'
    r'gui-0137|gui-0147|frm-0292|implantable|software as a medical device|'
    r'user fee\w*|gdufa|pdufa|bsufa|fee schedule|fees? for|'
    r'over-the-counter monograph|otc monograph|formal meetings? between fda|'
    r'advertis\w*|promotional|social media|pricing|reimbursement|tender|procurement|'
    r'orphan designation\w*|paediatric investigation plan\w*|withdrawn application\w*|'
    r'epar\s*[-–:]|summary of opinion|new medicines?:|'
    r'advisory committee.*meeting|flash report|webinar|workshop|symposium|conference|'
    r'meeting agenda|meeting minutes|summary record|job vacanc|recruitment|'
    r'budget 202\d|funding announcement|grant award|statement from the minister|'
    r'schedule\s*k\b|retail.*wholesale.*exemption|form 20c|'
    r'drug shortage\w*|medicine shortage\w*|recall alert|market action\w*'
    r')\b',
    re.I,
)

# Events / non-guideline domains that are ALWAYS excluded even if title mentions GMP/CGMP
ALWAYS_EXCLUDE_RE = re.compile(
    r'\b(webinar|workshop|symposium|conference|flash report|meeting agenda|meeting minutes|'
    r'summary record|job vacanc|recruitment|budget 202\d|funding announcement|grant award|'
    r'agency information collection activities|paperwork reduction act|omb review|'
    r'tobacco|e-cigarette|vape|vaping|nicotine|food safety|human food|infant formula|'
    r'dietary supplements?|pet food|animal feed|medicated feeds?|pesticide\w*|'
    r'veterinary\w*|animal drugs?|sunlamps?|'
    r'medical device\w*|mdel\b|gui-0016|gui-0064|gui-0079|gui-0137|gui-0147|frm-0292|'
    r'user fee\w*|gdufa|pdufa|bsufa|fee schedule|fees? for|'
    r'over-the-counter monograph|otc monograph|formal meetings? between fda|'
    r'data quality framework|structured medicinal product data|\bpms\b|\bidmp\b|adverse[- ]drug[- ]reaction|'
    r'advertis\w*|promotional|social media|'
    r'orphan designation\w*|paediatric investigation plan\w*|withdrawn application\w*|'
    r'epar\s*[-–:]|summary of opinion|recall alert|market action\w*|schedule\s*k\b)\b',
    re.I,
)

# India regulatory agency detector for general PIB RSS
INDIA_PHARMA_AUTH_RE = re.compile(
    r'\b(ministry of health and family welfare|mohfw|cdsco|'
    r'central drugs standard control|dcgi|drugs rules|drugs and cosmetics|'
    r'schedule\s*m|indian pharmacopoeia(?: commission)?|dtab|gsdp|'
    r'national drug regulator|drug quality|nsq)\b',
    re.I,
)

# Boilerplate PDFs to ignore during page link discovery
BOILERPLATE_PDF_RE = re.compile(
    r'(privacy|cookie|accessib|disclaimer|sitemap|'
    r'corporate[-_ ]plan|strategic[-_ ]plan|budget|stqc|newsletter|brochure|'
    r'contact[-_ ]us|terms[-_ ]of[-_ ]use|copyright|how[-_ ]to[-_ ]use)',
    re.I,
)
BOILERPLATE_GENERIC_RE = re.compile(r'(annual[-_ ]report|service[-_ ]charter|patient[-_ ]charter|charter)', re.I)

TRACKING_PARAMS = {
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'fbclid', 'gclid', 'mc_cid', 'mc_eid',
}


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        'User-Agent': USER_AGENT,
        'Accept': 'application/json, application/xml, text/xml, text/html, */*;q=0.8',
    })
    return s


def strip_markup(text: str) -> str:
    if not text:
        return ''
    return re.sub(r'\s+', ' ', BeautifulSoup(html.unescape(text), 'html.parser').get_text(' ', strip=True)).strip()


def xml_local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1].lower()


def is_pdf_url(url: str) -> bool:
    if not url or not url.lower().startswith('https://'):
        return False
    p = urllib.parse.urlparse(url)
    host = (p.hostname or '').lower()
    path = p.path.lower()
    if path.endswith('.pdf'):
        return True
    if FDA_MEDIA_PDF_RE.match(url):
        return True
    qs = urllib.parse.parse_qs(p.query, keep_blank_values=False)
    filenames = [v.strip().lower() for k, vals in qs.items() if k.lower() == 'filename' for v in vals]
    if host == 'health.ec.europa.eu' and '/document/download/' in path:
        if filenames:
            return any(fn.endswith('.pdf') for fn in filenames)
        return False
    if filenames and any(fn.endswith('.pdf') for fn in filenames):
        return True
    return False


def is_boilerplate_pdf(href: str, label: str, title: str) -> bool:
    unquoted = urllib.parse.unquote(href or '')
    if BOILERPLATE_PDF_RE.search(unquoted) or BOILERPLATE_PDF_RE.search(label or ''):
        return True
    if BOILERPLATE_GENERIC_RE.search(unquoted) or BOILERPLATE_GENERIC_RE.search(label or ''):
        if not re.search(r'\b(gmp|cgmp|quality|qms|pharmacovigilance|gdp|gsdp)\b', f'{label} {title}', re.I):
            return True
    return False


def normalize_url(url: str) -> str:
    """Normalize HTTPS URL while preserving meaningful identity query params (e.g. PRID, lang, filename)."""
    if not url:
        return ''
    url = url.strip()
    p = urllib.parse.urlparse(url)
    if p.scheme not in ('http', 'https') or not p.hostname:
        return ''
    scheme = 'https'
    host = p.hostname.lower()
    path = p.path.rstrip('/')
    if p.query:
        pairs = urllib.parse.parse_qsl(p.query, keep_blank_values=False)
        kept = [(k, v) for k, v in pairs if k.lower() not in TRACKING_PARAMS]
        query = urllib.parse.urlencode(sorted(kept))
    else:
        query = ''
    return urllib.parse.urlunparse((scheme, host, path, '', query, ''))


_FR_TITLE_SUFFIX_RE = re.compile(
    r'(?:\s*[;:]\s*(?:international council for harmonisation|draft guidance for industry|'
    r'final guidance for industry|guidance for industry|availability|request for comments|'
    r'program announcement))+\s*$',
    re.I,
)


def canonical_title(title: str) -> str:
    t = (title or '').strip()
    t = _FR_TITLE_SUFFIX_RE.sub('', t)
    return re.sub(r'[^a-z0-9]+', ' ', t.lower()).strip()


def title_key(regulator_group_name: str, rec_type: str, title: str, date_str: str) -> str:
    norm_title = canonical_title(title)
    return f'{regulator_group_name.lower()}|{rec_type.lower()}|{norm_title}|{date_str[:10]}'


def regulator_group(regulator: str) -> str:
    r = (regulator or '').lower()
    if 'fda' in r:
        return 'USFDA'
    if 'eu gmp' in r or 'european commission' in r or 'ema' in r:
        return 'EU GMP'
    if 'cdsco' in r or 'ministry of health' in r or 'mohfw' in r:
        return 'India'
    if 'tga' in r:
        return 'TGA'
    if 'health canada' in r:
        return 'Health Canada'
    return regulator or 'Other'


def _validate_https_host(url: str, allowed_hosts: set[str]) -> urllib.parse.ParseResult:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or '').lower()
    if p.scheme != 'https' or not host or host not in allowed_hosts:
        raise ValueError(f'Unapproved URL or host: {url}')
    return p


def _check_response_safety(resp: requests.Response, url: str) -> None:
    eff = urllib.parse.urlparse(resp.url or url)
    if 'abuse-detection' in eff.path.lower() or 'apology_objects' in eff.path.lower():
        raise BlockedAccessError(f'Access refused (anti-bot page): {resp.url or url}')
    if resp.status_code in (403, 429):
        raise BlockedAccessError(f'HTTP {resp.status_code} refused automated access: {resp.url or url}')
    resp.raise_for_status()
    ctype = resp.headers.get('Content-Type', '').lower()
    head = resp.text[:4000].lower() if resp.content and 'pdf' not in ctype else ''
    if any(tok in head for tok in ('abuse-detection-apology', 'abuse-detection', 'cf-chl-bypass', 'verify you are human')):
        raise BlockedAccessError(f'Anti-bot challenge page received: {resp.url or url}')


def safe_get(
    session: requests.Session,
    url: str,
    allowed_hosts: set[str],
    params: dict[str, Any] | None = None,
    timeout: int = TIMEOUT,
    retries: int = 0,
) -> requests.Response:
    """Perform an HTTPS GET validating every redirect hop against allowed_hosts."""
    _validate_https_host(url, allowed_hosts)
    attempt = 0
    while True:
        try:
            current_url = url
            current_params = params
            for _ in range(MAX_REDIRECTS + 1):
                _validate_https_host(current_url, allowed_hosts)
                resp = session.get(current_url, params=current_params, timeout=timeout, allow_redirects=False)
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get('Location', '').strip()
                    if not loc:
                        raise RuntimeError(f'Redirect without Location header: {current_url}')
                    next_url = urllib.parse.urljoin(current_url, loc)
                    _validate_https_host(next_url, allowed_hosts)
                    current_url = next_url
                    current_params = None
                    continue
                if resp.status_code in (500, 502, 503, 504) and attempt < retries:
                    attempt += 1
                    time.sleep(0.8 * attempt)
                    break
                _check_response_safety(resp, current_url)
                return resp
            else:
                raise RuntimeError(f'Too many redirects: {url}')
        except (requests.Timeout, requests.ConnectionError):
            if attempt < retries:
                attempt += 1
                time.sleep(0.8 * attempt)
                continue
            raise


def safe_post(
    session: requests.Session,
    url: str,
    allowed_hosts: set[str],
    *,
    json_body: dict[str, Any],
    headers: dict[str, str],
    timeout: int = TIMEOUT,
) -> requests.Response:
    """Perform an HTTPS POST with no cross-host/auth-leaking redirects."""
    _validate_https_host(url, allowed_hosts)
    resp = session.post(url, json=json_body, headers=headers, timeout=timeout, allow_redirects=False)
    if resp.status_code in (301, 302, 303, 307, 308):
        raise RuntimeError(f'Refusing to follow redirect on authenticated POST: {url} -> HTTP {resp.status_code}')
    if resp.status_code in (401, 403, 429):
        raise BlockedAccessError(f'HTTP {resp.status_code} refused automated access: {url}')
    resp.raise_for_status()
    return resp


class BlockedAccessError(RuntimeError):
    """Raised when a regulator explicitly refuses or challenges automated access."""


def parse_date(raw: str, date_order: str = 'dmy') -> str:
    if not raw:
        return ''
    s = raw.strip()
    # Explicit Record Date MM/DD/YYYY (FDA)
    m = re.search(r'Record\s*Date\s*:?\s*(\d{1,2})/(\d{1,2})/(20\d{2})', s, re.I)
    if m:
        month, day, year = map(int, m.groups())
        try:
            return dt.date(year, month, day).isoformat()
        except ValueError:
            pass
    # ISO YYYY-MM-DD (including ISO-8601 datetimes like 2026-12-10T00:00:00Z)
    m = re.search(r'(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?:$|[T\s\D])', s)
    if m:
        try:
            return dt.date(*map(int, m.groups())).isoformat()
        except ValueError:
            pass
    # Numeric DD/MM/YYYY or MM/DD/YYYY (caller specifies regional convention)
    m = re.search(r'\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b', s)
    if m:
        a, b, y = map(int, m.groups())
        pairs = ((b, a), (a, b)) if date_order == 'mdy' else ((a, b), (b, a))
        for day, month in pairs:
            try:
                return dt.date(y, month, day).isoformat()
            except ValueError:
                continue
    # DD Month YYYY or Month DD, YYYY
    for fmt in ('%d %B %Y', '%d %b %Y', '%B %d, %Y', '%b %d, %Y', '%d-%b-%Y', '%d-%B-%Y'):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    # RFC 2822 / RSS pubDate
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    return ''


def extract_date_from_pdf_filename(url: str) -> str:
    """Extract publication/revision date embedded in official PDF filenames (never invents today's date)."""
    if not url:
        return ''
    p = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(p.query)
    raw_name = (qs.get('filename') or [p.path.rsplit('/', 1)[-1]])[0]
    name = urllib.parse.unquote(raw_name).lower()
    # YYYY_MM_DD or YYYY-MM-DD
    m = re.search(r'(?<!\d)(20\d{2})[_-](0[1-9]|1[0-2])[_-](0[1-9]|[12]\d|3[01])(?!\d)', name)
    if m:
        try:
            return dt.date(*map(int, m.groups())).isoformat()
        except ValueError:
            pass
    # DD-MM_YYYY / rev30-03_2011 (avoid matching annex11_01-2011 as day 11)
    m = re.search(r'(?:(?<![a-z0-9])|(?<=_rev)|(?<=-rev))(0[1-9]|[12]\d|3[01])[_-](0[1-9]|1[0-2])[_-](20\d{2})(?!\d)', name)
    if m:
        d, mo, y = map(int, m.groups())
        try:
            return dt.date(y, mo, d).isoformat()
        except ValueError:
            pass
    # YYYYMMDD
    m = re.search(r'(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)', name)
    if m:
        try:
            return dt.date(*map(int, m.groups())).isoformat()
        except ValueError:
            pass
    # YYYY-MM or YYYY_MM
    m = re.search(r'(?<!\d)(20\d{2})[_-](0[1-9]|1[0-2])(?!\d)', name)
    if m:
        return f'{m.group(1)}-{m.group(2)}'
    # MM-YYYY or MM_YYYY
    m = re.search(r'(?<!\d)(0[1-9]|1[0-2])[_-](20\d{2})(?!\d)', name)
    if m:
        return f'{m.group(2)}-{m.group(1)}'
    # YYYYMM (e.g. glos4en200408_en.pdf, v4_an16_201510_en.pdf)
    m = re.search(r'(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)', name)
    if m:
        return f'{m.group(1)}-{m.group(2)}'
    # Bare 4-digit year (e.g. 2018_annex17_en.pdf, 2011_intro_en.pdf)
    m = re.search(r'(?:^|[_-])(20\d{2})(?:[_.-]|$)', name)
    if m:
        return m.group(1)
    return ''


def _extract_inline_pdfs(html_text: str) -> list[str]:
    if not html_text or 'https://' not in html_text.lower():
        return []
    out: list[str] = []
    for m in re.findall(r'https://[^\s"\'<>]+', html.unescape(html_text), flags=re.I):
        cand = m.rstrip(').,;]')
        if is_pdf_url(cand):
            out.append(cand)
    return out


def parse_feed_items(feed_bytes: bytes) -> list[tuple[dict[str, list[str]], list[str]]]:
    if re.search(rb'<!\s*ENTITY\b', feed_bytes[:16384], re.I):
        raise ValueError('Refusing XML feed containing entity declarations')
    root = ET.fromstring(feed_bytes)
    entries = [el for el in root.iter() if xml_local(el.tag) in {'item', 'entry'}]
    out: list[tuple[dict[str, list[str]], list[str]]] = []
    for entry in entries:
        fields: dict[str, list[str]] = {}
        links: list[str] = []
        for child in entry.iter():
            key = xml_local(child.tag)
            val = ''.join(child.itertext()).strip()
            if key in ('title', 'description', 'summary', 'content', 'encoded', 'pubdate', 'updated', 'published', 'date', 'guid', 'category'):
                if val:
                    fields.setdefault(key, []).append(val)
                    if key in ('description', 'summary', 'content', 'encoded'):
                        links.extend(_extract_inline_pdfs(val))
            if key == 'link':
                href = (child.attrib.get('href') or val).strip()
                if href.startswith('https://'):
                    links.append(href)
            if key == 'enclosure':
                href = child.attrib.get('url', '').strip()
                if href.startswith('https://'):
                    links.append(href)
        out.append((fields, list(dict.fromkeys(links))))
    return out


def first_field(fields: dict[str, list[str]], *keys: str) -> str:
    for k in keys:
        vals = fields.get(k)
        if vals:
            return strip_markup(vals[0])
    return ''


def is_quality_guideline(title: str, text: str = '', url: str = '', require_doc_type: bool = False, pdf_url: str = '') -> bool:
    """Return True strictly for pharmaceutical quality-related guidelines/rules/consultations."""
    t = (title or '').strip()
    body = f'{t} {text or ""}'.strip()
    pdf_hint = urllib.parse.unquote(urllib.parse.urlparse(pdf_url).path + ' ' + urllib.parse.urlparse(pdf_url).query) if pdf_url else ''
    if not t:
        return False
    # Always reject events, PRA notices, animal/food/dietary supplements, devices, fees, OTC admin, data frameworks, etc.
    if ALWAYS_EXCLUDE_RE.search(t) or (pdf_hint and ALWAYS_EXCLUDE_RE.search(pdf_hint)):
        return False
    if EXCLUDE_NON_QUALITY_RE.search(t):
        # Allow bioequivalence ONLY when paired explicitly with dissolution/CMC/GMP/stability/quality
        if re.search(r'\bbioequivalence\b', t, re.I) and re.search(r'\b(dissolution|cmc|c?gmp|stability|impurit\w*|quality)\b', t, re.I):
            pass
        else:
            return False
    if pdf_hint and EXCLUDE_NON_QUALITY_RE.search(pdf_hint):
        return False
    strong_title = bool(QUALITY_STRONG_RE.search(t))
    if not strong_title and (ALWAYS_EXCLUDE_RE.search(body[:600]) or EXCLUDE_NON_QUALITY_RE.search(body[:600])):
        return False
    if require_doc_type and not (DOC_TYPE_RE.search(t) or DOC_TYPE_RE.search(body[:400])):
        return False
    if strong_title:
        return True
    # Secondary rule: require BOTH quality concept AND pharma/drug context in title/text
    if QUALITY_STRONG_RE.search(body):
        if PHARMA_CONTEXT_RE.search(body) or any(h in (url or '').lower() for h in ('eudralex', 'cdsco', 'egazette', 'tga.gov.au', 'ema.europa.eu')):
            return True
    if QUALITY_CONTEXT_RE.search(t) and PHARMA_CONTEXT_RE.search(body):
        return True
    return False


def infer_guideline_status(title: str, text: str = '', feed_hint: str = '', pdf_url: str = '') -> str:
    tl = (title or '').lower()
    fl = (feed_hint or '').lower()
    pl = urllib.parse.unquote(pdf_url or '').lower()
    tx = (text or '').lower()
    # Scrub references to superseded/prior drafts so final guidances are not mislabeled as Draft
    tx_clean = re.sub(
        r'\b(?:finaliz\w*|replac\w*|supersed\w*|updat\w*|revis\w*|previous\w*|former)\s+(?:the\s+|a\s+|prior\s+|earlier\s+)?draft(?:\s+guidance|\s+rule|\s+guideline)?\b',
        ' ',
        tx,
    )
    tx_clean = re.sub(r'\bdraft\s+(?:issued|published|announced|dated)\s+(?:on|in)\b', ' ', tx_clean)

    # 1. Withdrawn / repealed / revoked in title
    if any(k in tl for k in ('withdrawn', 'repealed', 'revoked')):
        return 'Withdrawn'
    # 2. ICH formal step labels
    if re.search(r'\bstep\s*2[ab]?\b', f'{tl} {pl}'):
        return 'Draft / consultation'
    if re.search(r'\bstep\s*[45]\b', f'{tl} {pl}'):
        return 'Final'
    # 3. Title signals (explicit final BEFORE draft to catch "Final Guidance ... supersedes draft")
    if 'final guidance' in tl or 'final rule' in tl or 'final guideline' in tl or re.search(r'\bfinal\b', tl):
        return 'Final'
    if 'proposed rule' in tl or 'concept paper' in tl or 'draft guidance' in tl or re.search(r'\bdraft\b', tl):
        if 'consultation' in f'{tl} {fl}' or 'comment' in tl or 'proposed collection' in tl:
            return 'Draft / consultation'
        return 'Draft'
    if 'consultation' in tl or 'request for comments' in tl:
        return 'Draft / consultation'
    if re.search(r'(?:^|[-_/])draft(?:[-_./]|$)', pl):
        return 'Draft'
    # 4. Feed/document-type hints (e.g., Federal Register `type`)
    if fl == 'proposed rule':
        return 'Draft / consultation'
    if fl == 'rule':
        return 'Effective'
    # 5. Scrubbed body signals
    if 'withdrawn' in tx_clean or 'repealed' in tx_clean or 'revoked' in tx_clean:
        return 'Withdrawn'
    if re.search(r'\b(?:final guidance|finalizing|announcing the availability of a final)\b', tx_clean):
        return 'Final'
    if re.search(r'\b(?:draft guidance|proposed rule|concept paper|draft guideline)\b', tx_clean):
        if 'consultation' in f'{tx_clean} {fl}' or 'comment' in tx_clean:
            return 'Draft / consultation'
        return 'Draft'
    if 'consultation' in f'{tx_clean} {fl}':
        return 'Draft / consultation'
    if 'effective' in tx_clean or 'applicable as of' in tx_clean or 'entered into force' in tx_clean:
        return 'Effective'
    if re.search(r'\bfinal\b', tx_clean) or 'adopted' in tx_clean or fl == 'legislation':
        return 'Final'
    return 'Published (verify status)'


def score_pdf_candidate(href: str, label: str, title: str) -> int:
    hl = urllib.parse.unquote(href or '').lower()
    ll = (label or '').lower()
    if is_boilerplate_pdf(href, label, title):
        return -100
    score = 10 if is_pdf_url(href) else 0
    for kw in ('guideline', 'guidance', 'annex', 'chapter', 'draft', 'final', 'gsr', 'gazette', 'circular', 'notice', '483', 'pdf', 'download', 'english'):
        if kw in hl or kw in ll:
            score += 2
    if re.search(r'(?:/en/|[-_]en(?:[-_./]|$)|[-_]eng(?:[-_./]|$))', hl):
        score += 4
    # Reward token overlap with document title
    tokens = {
        tok for tok in re.findall(r'[a-z0-9]{4,}', (title or '').lower())
        if tok not in {'with', 'from', 'that', 'this', 'drug', 'drugs', 'guidance', 'guideline', 'products', 'human'}
    }
    for tok in list(tokens)[:12]:
        if tok in hl or tok in ll:
            score += 3
    # Penalize French bilingual copies without penalizing CFR ("21cfr.pdf", "21-cfr.pdf")
    hl_nocfr = re.sub(r'cfr', '', hl)
    if re.search(r'(?:/fr/|[-_]fra?(?:[-_./]|$))', hl_nocfr):
        score -= 8
    return score


def _is_hub_qa_page(base_url: str, title: str, candidate_count: int) -> bool:
    if candidate_count < 3:
        return False
    ul = (base_url or '').lower()
    tl = (title or '').lower()
    return (
        'questions-and-answers' in ul
        or 'questions-answers' in ul
        or 'questions and answers' in tl
    )


def extract_pdf_from_html(base_url: str, html_text: str, title: str, allowed_hosts: set[str], *, require_wl_match: bool = False) -> str:
    soup = BeautifulSoup(html_text, 'html.parser')
    candidates: list[tuple[int, str]] = []
    # Check anchors and iframes (CDSCO download_file_division.jsp uses iframe)
    for tag in soup.select('a[href], iframe[src]'):
        raw = (tag.get('href') or tag.get('src') or '').strip()
        if not raw or raw.startswith(('#', 'javascript:', 'mailto:')):
            continue
        full = urllib.parse.urljoin(base_url, raw)
        p = urllib.parse.urlparse(full)
        if p.scheme != 'https' or (p.hostname or '').lower() not in allowed_hosts:
            continue
        if not is_pdf_url(full):
            continue
        label = tag.get_text(' ', strip=True) if tag.name == 'a' else 'iframe-pdf'
        if require_wl_match and not re.search(r'(warning|letter|\bwl\b)', f'{full} {label}', re.I):
            continue
        sc = score_pdf_candidate(full, label, title)
        if sc > 0:
            candidates.append((sc, full))
    if not candidates:
        return ''
    unique_urls = {u for _, u in candidates}
    if _is_hub_qa_page(base_url, title, len(unique_urls)):
        return ''
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def resolve_pdf_on_page(
    session: requests.Session,
    page_url: str,
    title: str,
    allowed_hosts: set[str],
    state: dict[str, int],
    *,
    max_lookups: int = MAX_PDF_LOOKUPS_PER_SOURCE,
) -> str:
    """Resolve a direct PDF URL from an official regulator page, respecting host allowlists and rate limits."""
    try:
        _validate_https_host(page_url, allowed_hosts)
    except ValueError:
        return ''
    if is_pdf_url(page_url):
        return normalize_url(page_url)
    if state['lookups'] >= max_lookups:
        return ''
    state['lookups'] += 1
    if state['lookups'] > 1:
        time.sleep(POLITE_DELAY_SECONDS)
    try:
        resp = safe_get(session, page_url, allowed_hosts)
        ctype = resp.headers.get('Content-Type', '').lower()
        if 'pdf' in ctype:
            return normalize_url(resp.url)
        if 'html' not in ctype:
            return ''
        return extract_pdf_from_html(resp.url, resp.text, title, allowed_hosts)
    except BlockedAccessError:
        state['blocked'] = state.get('blocked', 0) + 1
        return ''
    except (requests.RequestException, RuntimeError, ValueError):
        return ''


class RecordStore:
    """Deduplicating record store preserving all existing verified records."""

    def __init__(self, records: list[dict[str, Any]]):
        self.records = list(records)
        self.by_url: dict[str, dict[str, Any]] = {}
        self.by_pdf: dict[str, dict[str, Any]] = {}
        self.by_key: dict[str, dict[str, Any]] = {}
        self.by_title_nodate: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for rec in self.records:
            self._index(rec)

    def _index(self, rec: dict[str, Any]) -> None:
        u = normalize_url(rec.get('url', ''))
        if u:
            self.by_url.setdefault(u, rec)
        p = normalize_url(rec.get('pdf_url', ''))
        if p:
            self.by_pdf.setdefault(p, rec)
        rg = regulator_group(rec.get('regulator', ''))
        rt = rec.get('type', '')
        ct = canonical_title(rec.get('title', ''))
        d = rec.get('date', '')
        if d or len(ct) >= 18:
            k = title_key(rg, rt, rec.get('title', ''), d)
            self.by_key.setdefault(k, rec)
        if rt == 'Guideline' and len(ct) >= 25:
            self.by_title_nodate.setdefault((rg.lower(), rt.lower(), ct), []).append(rec)

    def _find_near_date_match(self, rg: str, rt: str, title: str, date_str: str) -> dict[str, Any] | None:
        if rt != 'Guideline' or not date_str:
            return None
        ct = canonical_title(title)
        if len(ct) < 25:
            return None
        try:
            d_new = dt.date.fromisoformat(date_str[:10])
        except ValueError:
            return None
        for cand in self.by_title_nodate.get((rg.lower(), rt.lower(), ct), []):
            cd = (cand.get('date') or '')[:10]
            if not cd:
                continue
            try:
                if abs((d_new - dt.date.fromisoformat(cd)).days) <= 3:
                    return cand
            except ValueError:
                continue
        return None

    def add(self, rec: dict[str, Any]) -> bool:
        """Add record if new. Returns True if inserted, False if duplicate (may enrich pdf_url)."""
        u = normalize_url(rec.get('url', ''))
        p = normalize_url(rec.get('pdf_url', ''))
        rg = regulator_group(rec.get('regulator', ''))
        rt = rec.get('type', '')
        ct = canonical_title(rec.get('title', ''))
        d = rec.get('date', '')
        k = title_key(rg, rt, rec.get('title', ''), d)
        existing = (
            self.by_url.get(u)
            or (self.by_pdf.get(p) if p else None)
            or (self.by_key.get(k) if (d or len(ct) >= 18) else None)
            or self._find_near_date_match(rg, rt, rec.get('title', ''), d)
        )
        if existing is not None:
            # Enrich an existing record if we newly discovered an unowned verified direct PDF link
            if p and not existing.get('pdf_url') and p not in self.by_pdf:
                existing['pdf_url'] = p
                self.by_pdf[p] = existing
            return False
        if not u:
            return False
        rec['url'] = u
        rec['pdf_url'] = p
        self.records.append(rec)
        self._index(rec)
        return True


def new_source_report(name: str, endpoint: str) -> dict[str, Any]:
    return {
        'name': name,
        'endpoint': endpoint,
        'ok': False,
        'status': 'not_checked',
        'items_in_feed': 0,
        'qualified_items': 0,
        'new_records': 0,
        'added': [],
        'review_needed': [],
        'error': '',
    }


def _record_add(report: dict[str, Any], store: RecordStore, rec: dict[str, Any], added_global: list[dict[str, Any]]) -> None:
    if store.add(rec):
        summary = {
            'type': rec['type'],
            'regulator': rec['regulator'],
            'title': rec['title'],
            'date': rec['date'],
            'url': rec['url'],
            'pdf_url': rec.get('pdf_url', ''),
        }
        report['new_records'] += 1
        report['added'].append(summary)
        added_global.append(summary)


def _in_date_range(date_str: str, today: dt.date) -> bool:
    if not date_str:
        return False
    try:
        d = dt.date.fromisoformat(date_str[:10])
    except ValueError:
        return False
    return DATE_MIN <= d <= today + dt.timedelta(days=1)


# ---------------------------------------------------------------------------
# Collectors
# ---------------------------------------------------------------------------

def collect_usfda_483_rss(session: requests.Session, store: RecordStore, today: dt.date, added_global: list[dict[str, Any]]) -> dict[str, Any]:
    rep = new_source_report('USFDA Form 483 (OII FOIA RSS)', FDA_483_RSS)
    lookup_state = {'lookups': 0}
    try:
        resp = safe_get(session, FDA_483_RSS, HOSTS_FDA)
        if 'xml' not in resp.headers.get('Content-Type', '').lower() and not resp.content.lstrip().startswith(b'<?xml'):
            raise RuntimeError('FDA FOIA RSS endpoint returned non-XML content')
        items = parse_feed_items(resp.content)
        if not items:
            raise RuntimeError('RSS parsed but contained no items; possible format change')
        rep['items_in_feed'] = len(items)
        for fields, links in items:
            content = strip_markup(' '.join(v for vv in fields.values() for v in vv))
            if not INDIA_RE.search(content) or not FORM483_RE.search(content) or not PHARMA_FACILITY_RE.search(content):
                continue
            record_date = parse_date(content, 'mdy') or parse_date(first_field(fields, 'published', 'pubdate', 'updated'), 'mdy')
            title = first_field(fields, 'title')
            if not _in_date_range(record_date, today):
                rep['review_needed'].append({'title': title[:150], 'reason': 'missing/out-of-range record date'})
                continue
            rep['qualified_items'] += 1
            pdf_url = next((u for u in links if FDA_MEDIA_PDF_RE.match(u)), '')
            if not pdf_url:
                for link in links[:3]:
                    if '/about-fda/' in link:
                        pdf_url = resolve_pdf_on_page(session, link, title, HOSTS_FDA, lookup_state)
                        if pdf_url:
                            break
            if not pdf_url:
                rep['review_needed'].append({'title': title[:150], 'reason': 'no official FDA media PDF link found'})
                continue
            m_firm = re.search(
                r'Firm\s*Name\s*:?\s*(.+?)(?:\bRecord\s*Type\b|\bFEI\s*(?:No\.?|Number|#)\b|\bState\b|\bCountry\b|\bEstablishment\s*Type\b|$)',
                content,
                re.I,
            )
            company = m_firm.group(1).strip(' ,.;:-')[:160] if m_firm else re.split(r'\s[-|]\s|\s+483\s+issued', title, maxsplit=1, flags=re.I)[0][:160].strip()
            m_fei = re.search(r'FEI\s*(?:No\.?|Number|#)?\s*:?\s*(\d{7,12})', content, re.I)
            rec = {
                'type': 'Form 483',
                'regulator': 'USFDA',
                'company': company,
                'title': f'{company} | Form FDA 483',
                'date': record_date,
                'status': 'Published PDF',
                'url': pdf_url,
                'pdf_url': pdf_url,
                'source': 'FDA OII FOIA RSS',
                'country': 'India',
                'fei': m_fei.group(1) if m_fei else '',
                'location': '',
                'notes': 'Discovered in FDA OII FOIA Electronic Reading Room RSS. Date is record date where available.',
            }
            _record_add(rep, store, rec, added_global)
        rep['ok'] = True
        rep['status'] = 'ok'
    except BlockedAccessError as exc:
        rep['status'] = 'blocked'
        rep['error'] = str(exc)[:300]
    except (ET.ParseError, requests.RequestException, RuntimeError, ValueError) as exc:
        rep['status'] = 'error'
        rep['error'] = str(exc)[:300]
    return rep


def collect_usfda_guidance_federal_register(session: requests.Session, store: RecordStore, today: dt.date, added_global: list[dict[str, Any]]) -> dict[str, Any]:
    """Official U.S. Federal Register Open Data API — returns direct GovInfo PDF URLs with zero bot blocks."""
    rep = new_source_report('USFDA Quality Guidelines (Federal Register API)', FEDERAL_REGISTER_API)
    since = max(DATE_MIN, today - dt.timedelta(days=365)).isoformat()
    queries = ['guidance', 'CGMP', '"good manufacturing"', 'nitrosamine']
    seen_doc_nums: set[str] = set()
    try:
        for term in queries:
            for page in range(1, 5):
                params = {
                    'conditions[agencies][]': 'food-and-drug-administration',
                    'conditions[term]': term,
                    'conditions[publication_date][gte]': since,
                    'per_page': 100,
                    'page': page,
                    'order': 'newest',
                    'fields[]': [
                        'document_number', 'title', 'type', 'abstract', 'publication_date',
                        'html_url', 'pdf_url', 'docket_ids', 'comments_close_on', 'effective_on', 'citation',
                    ],
                }
                resp = safe_get(session, FEDERAL_REGISTER_API, HOSTS_FR, params=params)
                payload = resp.json()
                if not isinstance(payload, dict):
                    raise RuntimeError('Federal Register API returned non-object JSON payload')
                raw_results = payload.get('results')
                results = raw_results if isinstance(raw_results, list) else []
                rep['items_in_feed'] += len(results)
                for doc in results:
                    if not isinstance(doc, dict):
                        continue
                    doc_num = str(doc.get('document_number') or '').strip()
                    if not doc_num or doc_num in seen_doc_nums:
                        continue
                    seen_doc_nums.add(doc_num)
                    title = strip_markup(str(doc.get('title') or ''))
                    abstract = strip_markup(str(doc.get('abstract') or ''))
                    doc_type = str(doc.get('type') or '').strip()
                    pub_date = str(doc.get('publication_date') or '').strip()
                    html_url = str(doc.get('html_url') or '').strip()
                    pdf_url = str(doc.get('pdf_url') or '').strip()
                    if not _in_date_range(pub_date, today):
                        continue
                    if html_url:
                        try:
                            _validate_https_host(html_url, HOSTS_FR)
                        except ValueError:
                            html_url = ''
                    if pdf_url:
                        try:
                            _validate_https_host(pdf_url, HOSTS_FR)
                        except ValueError:
                            pdf_url = ''
                    if not (html_url or pdf_url):
                        continue
                    # Enforce quality-only guideline filter (including pdf_url hint)
                    if not is_quality_guideline(title, f'{doc_type} {abstract}', html_url, require_doc_type=True, pdf_url=pdf_url):
                        continue
                    rep['qualified_items'] += 1
                    status = infer_guideline_status(title, abstract, doc_type, pdf_url)
                    raw_dockets = doc.get('docket_ids')
                    clean_dockets = [
                        re.sub(r'^\s*docket\s*no\.?\s*', '', str(d), flags=re.I).strip()
                        for d in (raw_dockets if isinstance(raw_dockets, list) else [])
                        if d and str(d).strip()
                    ]
                    dockets = ', '.join(clean_dockets)
                    note_parts = [f'Federal Register {doc.get("citation") or doc_num} ({doc_type}).']
                    if dockets:
                        note_parts.append(f'Docket No.: {dockets}.')
                    if doc.get('comments_close_on'):
                        note_parts.append(f'Comments close: {doc["comments_close_on"]}.')
                    if doc.get('effective_on'):
                        note_parts.append(f'Effective: {doc["effective_on"]}.')
                    if abstract:
                        note_parts.append(abstract[:260])
                    rec = {
                        'type': 'Guideline',
                        'regulator': 'USFDA',
                        'company': '',
                        'title': title[:240],
                        'date': pub_date,
                        'status': status,
                        'url': html_url or pdf_url,
                        'pdf_url': pdf_url,
                        'source': 'Federal Register API (USFDA)',
                        'country': 'United States',
                        'fei': '',
                        'location': '',
                        'notes': ' '.join(note_parts)[:600],
                    }
                    _record_add(rep, store, rec, added_global)
                total_pages = int(payload.get('total_pages') or 1)
                if page >= total_pages or len(results) < 100:
                    break
                time.sleep(0.3)
        rep['ok'] = True
        rep['status'] = 'ok'
    except BlockedAccessError as exc:
        rep['status'] = 'blocked'
        rep['error'] = str(exc)[:300]
    except (requests.RequestException, ValueError, RuntimeError, TypeError) as exc:
        rep['status'] = 'error'
        rep['error'] = str(exc)[:300]
    return rep


def collect_usfda_drugs_rss(session: requests.Session, store: RecordStore, today: dt.date, added_global: list[dict[str, Any]]) -> dict[str, Any]:
    rep = new_source_report('USFDA Quality Guidelines (Drugs RSS)', FDA_DRUGS_RSS)
    lookup_state = {'lookups': 0}
    try:
        resp = safe_get(session, FDA_DRUGS_RSS, HOSTS_FDA)
        items = parse_feed_items(resp.content)
        rep['items_in_feed'] = len(items)
        for fields, links in items:
            title = first_field(fields, 'title')
            desc = first_field(fields, 'description', 'summary', 'content')
            pub_date = parse_date(first_field(fields, 'published', 'pubdate', 'updated'), 'mdy')
            page_url = links[0] if links else ''
            if not page_url or not _in_date_range(pub_date, today):
                continue
            pdf_candidates = [u for u in links if is_pdf_url(u)]
            pdf_url = max(pdf_candidates, key=lambda u: score_pdf_candidate(u, '', title)) if pdf_candidates else ''
            if not is_quality_guideline(title, desc, page_url, require_doc_type=True, pdf_url=pdf_url):
                continue
            rep['qualified_items'] += 1
            norm_page = normalize_url(page_url)
            already_has_pdf = (
                (norm_page in store.by_url and bool(store.by_url[norm_page].get('pdf_url')))
                or (pdf_url and normalize_url(pdf_url) in store.by_pdf)
                or bool(store._find_near_date_match('USFDA', 'Guideline', title, pub_date) and (store._find_near_date_match('USFDA', 'Guideline', title, pub_date) or {}).get('pdf_url'))
            )
            if not pdf_url and not already_has_pdf:
                pdf_url = resolve_pdf_on_page(session, page_url, title, HOSTS_FDA, lookup_state)
            notes = desc[:350] if desc and canonical_title(desc) != canonical_title(title) else 'Discovered in FDA Drugs RSS feed.'
            rec = {
                'type': 'Guideline',
                'regulator': 'USFDA',
                'company': '',
                'title': title[:240],
                'date': pub_date,
                'status': infer_guideline_status(title, desc, '', pdf_url),
                'url': page_url,
                'pdf_url': pdf_url,
                'source': "FDA What's New: Drugs RSS",
                'country': 'United States',
                'fei': '',
                'location': '',
                'notes': notes,
            }
            _record_add(rep, store, rec, added_global)
        rep['ok'] = True
        rep['status'] = 'ok'
    except BlockedAccessError as exc:
        rep['status'] = 'blocked'
        rep['error'] = str(exc)[:300]
    except (ET.ParseError, requests.RequestException, RuntimeError, ValueError) as exc:
        rep['status'] = 'error'
        rep['error'] = str(exc)[:300]
    return rep


def collect_usfda_warning_letters_ddapi(session: requests.Session, store: RecordStore, today: dt.date, added_global: list[dict[str, Any]]) -> dict[str, Any]:
    """Official FDA Data Dashboard API (requires optional FDA_DDAPI_USER & FDA_DDAPI_KEY secrets)."""
    endpoint = f'{FDA_DDAPI_BASE}/compliance_actions'
    rep = new_source_report('USFDA Warning Letters - India (FDA Data Dashboard API)', endpoint)
    api_user = os.environ.get('FDA_DDAPI_USER', '').strip()
    api_key = os.environ.get('FDA_DDAPI_KEY', '').strip()
    if not api_user or not api_key:
        rep['status'] = 'skipped_no_credentials'
        rep['error'] = 'Set optional GitHub Secrets FDA_DDAPI_USER and FDA_DDAPI_KEY (free FDA Data Dashboard API account) for unblocked Warning Letter sync.'
        return rep
    try:
        body = {
            'start': 1,
            'rows': 500,
            'sort': 'ActionTakenDate',
            'sortorder': 'DESC',
            'returntotalcount': True,
            'filters': {
                'CountryCode': ['IN'],
                'ActionType': ['Warning Letter'],
                'Center': ['CDER', 'CBER'],
                'ActionTakenDateFrom': [DATE_MIN.isoformat()],
            },
            'columns': [
                'FEINumber', 'LegalName', 'City', 'State', 'CountryName',
                'Center', 'ProductType', 'ActionType', 'ActionTakenDate',
                'CaseInjunctionID', 'FirmProfileURL',
            ],
        }
        headers = {
            'Authorization-User': api_user,
            'Authorization-Key': api_key,
            'Content-Type': 'application/json',
        }
        resp = safe_post(session, endpoint, HOSTS_FDA_DDAPI, json_body=body, headers=headers, timeout=TIMEOUT)
        payload = resp.json()
        if not isinstance(payload, dict):
            raise RuntimeError('FDA DDAPI returned non-object JSON payload')
        raw_rows = payload.get('result')
        rows = raw_rows if isinstance(raw_rows, list) else []
        rep['items_in_feed'] = len(rows)
        for row in rows:
            if not isinstance(row, dict):
                continue
            company = str(row.get('LegalName') or '').strip()
            action_date = parse_date(str(row.get('ActionTakenDate') or ''), 'mdy')
            fei = str(row.get('FEINumber') or '').strip()
            case_id = str(row.get('CaseInjunctionID') or '').strip()
            center = str(row.get('Center') or '').strip()
            city = str(row.get('City') or '').strip()
            state_name = str(row.get('State') or '').strip()
            profile_url = str(row.get('FirmProfileURL') or '').strip()
            if not company or not _in_date_range(action_date, today):
                continue
            if profile_url:
                try:
                    _validate_https_host(profile_url, HOSTS_FDA_DASHBOARD_LINKS)
                except ValueError:
                    profile_url = ''
            if not profile_url:
                key_part = urllib.parse.quote(case_id or f'{fei}-{action_date}', safe='')
                profile_url = f'https://datadashboard.fda.gov/oii/cd/complianceactions.htm?ref={key_part}'
            rep['qualified_items'] += 1
            title = f'{company} - {case_id}' if case_id else f'{company} - Warning Letter'
            loc = ', '.join(x for x in (city, state_name, 'India') if x)
            rec = {
                'type': 'Warning Letter',
                'regulator': 'USFDA',
                'company': company,
                'title': title,
                'date': action_date,
                'status': 'Issued',
                'url': profile_url,
                'pdf_url': '',
                'source': f'FDA Data Dashboard API ({center})',
                'country': 'India',
                'fei': fei,
                'location': loc,
                'notes': f'Center: {center}; ProductType: {row.get("ProductType") or "Drugs"}. FDA DDAPI links to firm profile; confirm official letter page.',
            }
            _record_add(rep, store, rec, added_global)
        rep['ok'] = True
        rep['status'] = 'ok'
    except BlockedAccessError as exc:
        rep['status'] = 'blocked'
        rep['error'] = str(exc)[:300]
    except (requests.RequestException, ValueError, RuntimeError, TypeError) as exc:
        rep['status'] = 'error'
        rep['error'] = str(exc)[:300]
    return rep


def _extract_wl_recipient_block(html_text: str) -> str:
    """Return the recipient/header portion of a Warning Letter HTML page so import mentions don't trigger India match."""
    soup = BeautifulSoup(html_text, 'html.parser')
    for tag in soup.select('script, style, nav, footer, header'):
        tag.decompose()
    main = soup.select_one('main, article, .inset-column, #main-content') or soup
    txt = re.sub(r'\s+', ' ', main.get_text(' ', strip=True)).strip()
    # Focus on MARCS-CMS / recipient address block before the letter body starts ("Dear ...")
    m_dear = re.search(r'\bDear\s+(?:Mr\.|Ms\.|Mrs\.|Dr\.|Sir|Madam|Managing|Director|President)', txt, re.I)
    if m_dear:
        return txt[:m_dear.start()][:1500]
    return txt[:1500]


def collect_usfda_warning_letters_page(session: requests.Session, store: RecordStore, today: dt.date, added_global: list[dict[str, Any]]) -> dict[str, Any]:
    """Polite check of official FDA Warning Letters listing page; stops cleanly if anti-bot blocks access."""
    rep = new_source_report('USFDA Warning Letters - India (FDA.gov page)', FDA_WARNING_LETTERS_PAGE)
    lookup_state = {'lookups': 0}
    try:
        resp = safe_get(session, FDA_WARNING_LETTERS_PAGE, HOSTS_FDA)
        soup = BeautifulSoup(resp.text, 'html.parser')
        rows = soup.select('table tr')
        rep['items_in_feed'] = sum(1 for tr in rows if tr.select('td'))
        for tr in rows:
            tds = [td.get_text(' ', strip=True) for td in tr.select('td')]
            if len(tds) < 4:
                continue
            a = tr.select_one('a[href*="/warning-letters/"]')
            if not a:
                continue
            letter_url = urllib.parse.urljoin(FDA_WARNING_LETTERS_PAGE, a.get('href', '').strip())
            try:
                _validate_https_host(letter_url, HOSTS_FDA)
            except ValueError:
                continue
            row_text = ' | '.join(tds)
            if not re.search(r'\b(cder|cber|opqo|oii|\boc\b|drug|biologic|pharma)\b', row_text, re.I):
                continue
            if NON_PHARMA_WL_RE.search(row_text):
                continue
            if normalize_url(letter_url) in store.by_url:
                continue
            if lookup_state['lookups'] >= MAX_PDF_LOOKUPS_PER_SOURCE:
                break
            lookup_state['lookups'] += 1
            time.sleep(POLITE_DELAY_SECONDS)
            try:
                lresp = safe_get(session, letter_url, HOSTS_FDA)
            except BlockedAccessError:
                raise
            except (requests.RequestException, RuntimeError, ValueError):
                continue
            letter_text = strip_markup(lresp.text)
            recipient_block = _extract_wl_recipient_block(lresp.text)
            if not INDIA_RE.search(recipient_block) or not PHARMA_FACILITY_RE.search(letter_text):
                continue
            issue_date = parse_date(tds[1], 'mdy') or parse_date(tds[0], 'mdy')
            if not _in_date_range(issue_date, today):
                continue
            rep['qualified_items'] += 1
            company = a.get_text(' ', strip=True)[:160]
            pdf_url = extract_pdf_from_html(letter_url, lresp.text, company, HOSTS_FDA, require_wl_match=True)
            m_fei = re.search(r'FEI\s*(?:No\.?|Number|#)?\s*:?\s*(\d{7,12})', letter_text, re.I)
            rec = {
                'type': 'Warning Letter',
                'regulator': 'USFDA',
                'company': company,
                'title': f'{company} - Warning Letter',
                'date': issue_date,
                'status': 'Issued',
                'url': letter_url,
                'pdf_url': pdf_url,
                'source': 'FDA official Warning Letter page',
                'country': 'India',
                'fei': m_fei.group(1) if m_fei else '',
                'location': 'India',
                'notes': f'Subject: {tds[4][:200]}' if len(tds) > 4 else 'Discovered on FDA Warning Letters listing.',
            }
            _record_add(rep, store, rec, added_global)
        rep['ok'] = True
        rep['status'] = 'ok'
    except BlockedAccessError as exc:
        rep['status'] = 'blocked'
        rep['error'] = str(exc)[:300]
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        rep['status'] = 'error'
        rep['error'] = str(exc)[:300]
    return rep


def collect_rss_group(
    session: requests.Session,
    store: RecordStore,
    today: dt.date,
    added_global: list[dict[str, Any]],
    *,
    name: str,
    feeds: list[tuple[str, str]],
    allowed_hosts: set[str],
    regulator: str,
    country: str,
    source_label: str,
    require_india_auth: bool = False,
    retries: int = 0,
) -> dict[str, Any]:
    rep = new_source_report(name, feeds[0][1])
    rep['feeds'] = {}
    group_lookups = {'lookups': 0, 'blocked': 0}
    ok_count = 0
    blocked_count = 0
    errors: list[str] = []
    for feed_key, feed_url in feeds:
        feed_lookups = {'lookups': 0, 'blocked': 0}
        try:
            resp = safe_get(session, feed_url, allowed_hosts, retries=retries)
            items = parse_feed_items(resp.content)
            rep['feeds'][feed_key] = {'ok': True, 'items': len(items), 'url': feed_url}
            rep['items_in_feed'] += len(items)
            ok_count += 1
            for fields, links in items:
                title = first_field(fields, 'title')
                desc = first_field(fields, 'description', 'summary', 'encoded', 'content')
                pub_date = parse_date(first_field(fields, 'published', 'pubdate', 'updated', 'date'))
                page_url = next((u for u in links if u.startswith('https://')), '')
                if not page_url or not _in_date_range(pub_date, today):
                    continue
                if require_india_auth and not INDIA_PHARMA_AUTH_RE.search(f'{title} {desc}'):
                    continue
                noisy = feed_key in ('ema-whats-new', 'ec-health-updates', 'ec-health-publications', 'pib')
                pdf_candidates = [u for u in links if is_pdf_url(u)]
                pdf_url = max(pdf_candidates, key=lambda u: score_pdf_candidate(u, '', title)) if pdf_candidates else ''
                if pdf_url and score_pdf_candidate(pdf_url, '', title) < 0:
                    pdf_url = ''
                if not is_quality_guideline(title, desc, page_url, require_doc_type=noisy, pdf_url=pdf_url):
                    continue
                rep['qualified_items'] += 1
                # Skip remote PDF fetch if already stored with a PDF
                norm_page = normalize_url(page_url)
                already_has_pdf = (
                    (norm_page in store.by_url and bool(store.by_url[norm_page].get('pdf_url')))
                    or (pdf_url and normalize_url(pdf_url) in store.by_pdf)
                )
                if not pdf_url and not already_has_pdf and group_lookups['lookups'] < MAX_PDF_LOOKUPS_PER_GROUP:
                    before = feed_lookups['lookups']
                    pdf_url = resolve_pdf_on_page(
                        session,
                        page_url,
                        title,
                        allowed_hosts,
                        feed_lookups,
                        max_lookups=MAX_PDF_LOOKUPS_PER_FEED,
                    )
                    group_lookups['lookups'] += feed_lookups['lookups'] - before
                    # Re-check exclusion against resolved PDF URL (catches ADR/PV PDFs on generic titles)
                    if pdf_url and not is_quality_guideline(title, desc, page_url, require_doc_type=noisy, pdf_url=pdf_url):
                        rep['qualified_items'] -= 1
                        continue
                reg_value = regulator
                if require_india_auth and 'cdsco' in f'{title} {desc}'.lower() and 'mohfw' not in title.lower():
                    reg_value = 'CDSCO'
                notes = desc[:320] if desc and canonical_title(desc) != canonical_title(title) else ''
                if not pdf_url:
                    notes = (notes + ' No direct PDF link detected on official page.').strip()
                rec = {
                    'type': 'Guideline',
                    'regulator': reg_value,
                    'company': '',
                    'title': title[:240],
                    'date': pub_date,
                    'status': infer_guideline_status(title, desc, feed_key, pdf_url),
                    'url': page_url,
                    'pdf_url': pdf_url,
                    'source': f'{source_label} ({feed_key})',
                    'country': country,
                    'fei': '',
                    'location': '',
                    'notes': notes,
                }
                _record_add(rep, store, rec, added_global)
        except BlockedAccessError as exc:
            blocked_count += 1
            rep['feeds'][feed_key] = {'ok': False, 'status': 'blocked', 'error': str(exc)[:200], 'url': feed_url}
            errors.append(f'{feed_key}: blocked')
        except (ET.ParseError, requests.RequestException, RuntimeError, ValueError) as exc:
            rep['feeds'][feed_key] = {'ok': False, 'status': 'error', 'error': str(exc)[:200], 'url': feed_url}
            errors.append(f'{feed_key}: {str(exc)[:100]}')
    if ok_count > 0:
        rep['ok'] = True
        rep['status'] = 'ok' if not errors else 'partial'
        if errors:
            rep['error'] = '; '.join(errors)[:400]
    else:
        rep['status'] = 'blocked' if blocked_count > 0 and blocked_count == len(feeds) else 'error'
        rep['error'] = '; '.join(errors)[:400] or 'No feeds reachable'
    return rep


def _enrich_vol4_title(a_tag: Any, raw_title: str, href: str) -> str:
    """Restore Annex / Chapter / Vol 4 context when EudraLex anchor text omits it."""
    if re.search(r'\b(annex\s*\d|chapter\s*\d|eudralex|vol(?:ume)?\s*4)\b', raw_title, re.I):
        return raw_title
    # Check surrounding table row / list item text for Annex N or Chapter N
    parent = a_tag.find_parent(['tr', 'li', 'p'])
    if parent is not None:
        ptxt = re.sub(r'\s+', ' ', parent.get_text(' ', strip=True)).strip()
        m = re.search(r'\b(Annex\s*\d+[A-Z]?|Chapter\s*\d+)\b', ptxt, re.I)
        if m:
            prefix = m.group(1)
            prefix = prefix[0].upper() + prefix[1:]
            return f'EU GMP {prefix} - {raw_title}'
    # Fallback: extract Annex number from PDF filename (e.g. anx12_en.pdf, annex14_..., gmp-an1_..., v4_an16_...)
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
    fn = urllib.parse.unquote((qs.get('filename') or [href.rsplit('/', 1)[-1]])[0]).lower()
    m = re.search(r'(?:annex|anx|[-_]an)0*(\d{1,2}[a-z]?)(?:[_.-]|$)', fn)
    if m:
        return f'EU GMP Annex {m.group(1).upper()} - {raw_title}'
    if raw_title.lower() in ('introduction', 'glossary'):
        return f'EU GMP Vol 4 - {raw_title}'
    return raw_title


def collect_eu_vol4_page(session: requests.Session, store: RecordStore, today: dt.date, added_global: list[dict[str, Any]]) -> dict[str, Any]:
    """Scan official EudraLex Volume 4 page for PDF links with honest filename-derived dates."""
    rep = new_source_report('EU GMP EudraLex Volume 4 page', EU_VOL4_PAGE)
    try:
        resp = safe_get(session, EU_VOL4_PAGE, HOSTS_EU, retries=1)
        soup = BeautifulSoup(resp.text, 'html.parser')
        links = soup.select('main a[href], article a[href], a[href*="/document/download/"], a[href]')
        seen_hrefs: set[str] = set()
        rep['items_in_feed'] = 0
        for a in links:
            href = urllib.parse.urljoin(EU_VOL4_PAGE, a.get('href', '').strip())
            if not is_pdf_url(href):
                continue
            p = urllib.parse.urlparse(href)
            if (p.hostname or '').lower() not in HOSTS_EU:
                continue
            norm = normalize_url(href)
            if norm in seen_hrefs:
                continue
            seen_hrefs.add(norm)
            rep['items_in_feed'] += 1
            raw_title = re.sub(r'\s+', ' ', a.get_text(' ', strip=True)).strip()
            if len(raw_title) < 6 or is_boilerplate_pdf(href, raw_title, raw_title):
                continue
            if EXCLUDE_NON_QUALITY_RE.search(raw_title):
                continue
            rep['qualified_items'] += 1
            if norm in store.by_url or norm in store.by_pdf:
                continue
            title = _enrich_vol4_title(a, raw_title, href)
            file_date = extract_date_from_pdf_filename(href)
            note = (
                f'Listed on EudraLex Volume 4 page; date ({file_date}) derived from official PDF filename — verify effective date inside PDF.'
                if file_date
                else 'Listed on EudraLex Volume 4 page; no publication date embedded in filename — verify effective date inside PDF.'
            )
            rec = {
                'type': 'Guideline',
                'regulator': 'EU GMP',
                'company': '',
                'title': title[:240],
                'date': file_date,
                'status': 'Listed in Volume 4 (verify effective date)',
                'url': href,
                'pdf_url': href,
                'source': 'European Commission EudraLex Volume 4',
                'country': 'European Union',
                'fei': '',
                'location': '',
                'notes': note,
            }
            _record_add(rep, store, rec, added_global)
        rep['ok'] = True
        rep['status'] = 'ok'
    except BlockedAccessError as exc:
        rep['status'] = 'blocked'
        rep['error'] = str(exc)[:300]
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        rep['status'] = 'error'
        rep['error'] = str(exc)[:300]
    return rep


def collect_cdsco_pages(session: requests.Session, store: RecordStore, today: dt.date, added_global: list[dict[str, Any]]) -> dict[str, Any]:
    """Scan official CDSCO document tables (may time out from non-India GitHub runners)."""
    rep = new_source_report('India CDSCO Notifications & Circulars', CDSCO_PAGES[0][1])
    rep['pages'] = {}
    lookup_state = {'lookups': 0}
    ok_count = 0
    blocked_count = 0
    errors: list[str] = []
    for section, page_url in CDSCO_PAGES:
        try:
            resp = safe_get(session, page_url, HOSTS_INDIA, timeout=18, retries=1)
            soup = BeautifulSoup(resp.text, 'html.parser')
            rows = [tr for tr in soup.select('table tr') if tr.select('td')]
            rep['pages'][section] = {'ok': True, 'rows': len(rows)}
            rep['items_in_feed'] += len(rows)
            ok_count += 1
            for tr in rows[:40]:
                tds = tr.select('td')
                if len(tds) < 3:
                    continue
                row_title = strip_markup(tds[1].get_text(' ', strip=True))
                row_date = ''
                for td in tds[2:]:
                    row_date = parse_date(td.get_text(' ', strip=True))
                    if row_date:
                        break
                anchors = tr.select('a[href]')
                if not anchors or not row_title:
                    continue
                # Prefer direct PDF / download links over arbitrary title anchors
                link_el = next(
                    (
                        el for el in anchors
                        if is_pdf_url(urllib.parse.urljoin(page_url, el.get('href', '').strip()))
                        or re.search(r'(download|view|pdf)', el.get_text(' ', strip=True) + ' ' + el.get('href', ''), re.I)
                    ),
                    anchors[0],
                )
                doc_url = urllib.parse.urljoin(page_url, link_el.get('href', '').strip())
                try:
                    _validate_https_host(doc_url, HOSTS_INDIA)
                except ValueError:
                    continue
                if not row_date or not _in_date_range(row_date, today):
                    continue
                if not is_quality_guideline(row_title, '', doc_url, require_doc_type=False):
                    continue
                rep['qualified_items'] += 1
                pdf_url = doc_url if is_pdf_url(doc_url) else resolve_pdf_on_page(session, doc_url, row_title, HOSTS_INDIA, lookup_state)
                rec = {
                    'type': 'Guideline',
                    'regulator': 'CDSCO',
                    'company': '',
                    'title': row_title[:240],
                    'date': row_date,
                    'status': infer_guideline_status(row_title, '', section, pdf_url),
                    'url': pdf_url or doc_url,
                    'pdf_url': pdf_url,
                    'source': f'CDSCO {section.replace("-", " ").title()}',
                    'country': 'India',
                    'fei': '',
                    'location': '',
                    'notes': 'Discovered on CDSCO official document table.',
                }
                _record_add(rep, store, rec, added_global)
        except BlockedAccessError as exc:
            blocked_count += 1
            rep['pages'][section] = {'ok': False, 'status': 'blocked', 'error': str(exc)[:180]}
            errors.append(f'{section}: blocked')
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            rep['pages'][section] = {'ok': False, 'status': 'error', 'error': str(exc)[:180]}
            errors.append(f'{section}: {str(exc)[:100]}')
    if ok_count > 0:
        rep['ok'] = True
        rep['status'] = 'ok' if not errors else 'partial'
        if errors:
            rep['error'] = '; '.join(errors)[:450]
    else:
        rep['status'] = 'blocked' if blocked_count > 0 and blocked_count == len(CDSCO_PAGES) else 'error'
        rep['error'] = ('; '.join(errors)[:420] + ' (Note: cdsco.gov.in often drops non-Indian runner IPs.)').strip()
    return rep


def run_all_monitors(records_path: pathlib.Path = RECORDS_PATH, session: requests.Session | None = None) -> tuple[dict[str, Any], int]:
    if not records_path.is_file():
        raise FileNotFoundError(f'{records_path} missing')
    existing = json.loads(records_path.read_text(encoding='utf-8'))
    store = RecordStore(existing)
    sess = session or make_session()
    today = dt.datetime.now(dt.timezone.utc).date()
    added_global: list[dict[str, Any]] = []

    sources: dict[str, dict[str, Any]] = {}
    sources['usfda_483_rss'] = collect_usfda_483_rss(sess, store, today, added_global)
    sources['usfda_guidance_fr'] = collect_usfda_guidance_federal_register(sess, store, today, added_global)
    sources['usfda_drugs_rss'] = collect_usfda_drugs_rss(sess, store, today, added_global)
    sources['usfda_wl_ddapi'] = collect_usfda_warning_letters_ddapi(sess, store, today, added_global)
    sources['usfda_wl_page'] = collect_usfda_warning_letters_page(sess, store, today, added_global)
    sources['tga_rss'] = collect_rss_group(
        sess, store, today, added_global,
        name='TGA Quality Guidelines (Australia RSS)',
        feeds=TGA_FEEDS,
        allowed_hosts=HOSTS_TGA,
        regulator='TGA',
        country='Australia',
        source_label='TGA RSS',
        retries=MAX_RETRIES,
    )
    sources['health_canada_rss'] = collect_rss_group(
        sess, store, today, added_global,
        name='Health Canada Quality Guidelines (RSS)',
        feeds=HEALTH_CANADA_FEEDS,
        allowed_hosts=HOSTS_HC,
        regulator='Health Canada',
        country='Canada',
        source_label='Health Canada RSS',
    )
    sources['eu_gmp_rss'] = collect_rss_group(
        sess, store, today, added_global,
        name='EU GMP / EMA Quality Guidelines (RSS)',
        feeds=EU_FEEDS,
        allowed_hosts=HOSTS_EU,
        regulator='EU GMP',
        country='European Union',
        source_label='EMA / EC RSS',
    )
    sources['eu_gmp_vol4'] = collect_eu_vol4_page(sess, store, today, added_global)
    sources['india_pib_rss'] = collect_rss_group(
        sess, store, today, added_global,
        name='India MoHFW / CDSCO (PIB RSS)',
        feeds=[('pib', PIB_RSS)],
        allowed_hosts=HOSTS_INDIA,
        regulator='Ministry of Health and Family Welfare',
        country='India',
        source_label='PIB / MoHFW RSS',
        require_india_auth=True,
    )
    sources['india_cdsco'] = collect_cdsco_pages(sess, store, today, added_global)

    ok_sources = sum(1 for s in sources.values() if s['status'] == 'ok')
    partial_sources = sum(1 for s in sources.values() if s['status'] == 'partial')
    blocked_sources = sum(1 for s in sources.values() if s['status'] == 'blocked')
    failed_sources = sum(1 for s in sources.values() if s['status'] == 'error')
    working_sources = ok_sources + partial_sources

    # Sort deterministically: dated newest first, then undated alphabetically
    store.records.sort(key=lambda x: (x.get('date') or '', x.get('title') or ''), reverse=True)
    tmp_path = records_path.with_suffix('.json.tmp')
    tmp_path.write_text(json.dumps(store.records, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(tmp_path, records_path)

    overall_status = (
        'ok' if working_sources > 0 and partial_sources == 0 and failed_sources == 0 and blocked_sources == 0
        else ('partial' if working_sources > 0 else 'failed')
    )
    report = {
        'checked_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'status': overall_status,
        'scope': 'India Form 483, India Warning Letters, Quality-only Guidelines (India, USFDA, TGA, Health Canada, EU GMP)',
        'ok_sources': ok_sources,
        'partial_sources': partial_sources,
        'blocked_sources': blocked_sources,
        'failed_sources': failed_sources,
        'total_records': len(store.records),
        'new_records': len(added_global),
        'added': added_global,
        'sources': sources,
        'note': (
            'Quality-only guidelines filter active. Direct PDF links are populated whenever '
            'published by the regulator. Blocked/unavailable sources are reported honestly and '
            'never overwrite existing records.'
        ),
    }
    exit_code = 0 if working_sources > 0 else 1
    return report, exit_code


def main() -> int:
    report, exit_code = run_all_monitors()
    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_status = STATUS_PATH.with_suffix('.json.tmp')
    tmp_status.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(tmp_status, STATUS_PATH)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if exit_code:
        print('ERROR: All regulatory sources failed; existing records retained.', file=sys.stderr)
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
