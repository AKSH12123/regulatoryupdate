"""Monitor newly published Indian pharmaceutical Form 483 PDFs from official FDA RSS.

This tool covers ONLY RSS items that are identifiable as India + Form 483 +
pharmaceuticals and have a verified FDA media PDF link. Not all 483s are published.
It never pretends a blocked source is healthy and never fabricates new records.
"""
import datetime as dt
import html
import json
import os
import pathlib
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parent
RECORDS = ROOT / 'data' / 'records.json'
STATUS = ROOT / 'data' / 'refresh_status.json'
FEED = 'https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/ora-foia-electronic-reading-room/rss.xml'
FDA_HOSTS = {'www.fda.gov', 'fda.gov'}
DATE_MIN = dt.date(2024, 1, 1)
MANUFACTURING = re.compile(
    r'\b(pharma(?:ceutical)?s?|human drug|drug (?:product|substance|manufactur|test)|'
    r'api manufactur|sterile|non.sterile|biologics?|contract testing|drug establishment)\b', re.I)
FORM483 = re.compile(r'\b(?:form\s*(?:fda\s*)?[- ]?483|record\s*type\s*:?\s*483|483\s*issued)\b', re.I)
INDIA = re.compile(r'\bIndia\b', re.I)
PDF = re.compile(r'^https://(?:www\.)?fda\.gov/media/\d+/download(?:\?.*)?$', re.I)
TIMEOUT = 24
session = requests.Session()
session.headers.update({'User-Agent': 'PharmaRegulatoryReferenceMonitor/2.0 (public official RSS; rate-limited)'})


def request(url):
    p = urllib.parse.urlparse(url)
    if p.scheme != 'https' or p.hostname not in FDA_HOSTS:
        raise ValueError('Not an approved FDA URL')
    response = session.get(url, timeout=TIMEOUT, allow_redirects=True)
    effective = urllib.parse.urlparse(response.url)
    if effective.hostname not in FDA_HOSTS or 'abuse-detection' in effective.path or 'apology_objects' in effective.path:
        raise RuntimeError('FDA refused automated access: ' + response.url)
    response.raise_for_status()
    if ('abuse-detection' in response.text[:3000].lower() or
            'abuse-detection-apology' in response.text[:3000].lower()):
        raise RuntimeError('FDA anti-bot page received: ' + response.url)
    return response


def strip_markup(text):
    return BeautifulSoup(html.unescape(text or ''), 'html.parser').get_text(' ', strip=True)


def xml_local(tag):
    return tag.rsplit('}', 1)[-1].lower()


def elements(feed_bytes):
    root = ET.fromstring(feed_bytes)
    entries = [el for el in root.iter() if xml_local(el.tag) in {'item', 'entry'}]
    for entry in entries:
        fields = {}
        all_links = []
        for child in entry.iter():
            key = xml_local(child.tag)
            val = ''.join(child.itertext()).strip()
            if key in ('title', 'description', 'summary', 'content', 'pubdate', 'updated', 'published', 'guid', 'category'):
                if val:
                    fields.setdefault(key, []).append(val)
            if key == 'link':
                link = child.attrib.get('href') or val
                if link and link.startswith('https://'):
                    all_links.append(link)
            if key == 'enclosure':
                link = child.attrib.get('url', '')
                if link.startswith('https://'):
                    all_links.append(link)
        yield fields, list(dict.fromkeys(all_links))


def get_date(fields, body):
    # Record Date (not the web posting date) is preferred where explicitly provided.
    match = re.search(r'Record\s*Date\s*:?\s*(\d{1,2}/\d{1,2}/20\d{2})', body, re.I)
    if match:
        month, day, year = map(int, match.group(1).split('/'))
        try:
            return dt.date(year, month, day).isoformat()
        except ValueError:
            pass
    match = re.search(r'\b(\d{1,2}/\d{1,2}/20\d{2})\b', body)
    if match:
        try:
            return dt.datetime.strptime(match.group(), '%m/%d/%Y').date().isoformat()
        except ValueError:
            pass
    for key in ('published', 'pubdate', 'updated'):
        for value in fields.get(key, []):
            try:
                return parsedate_to_datetime(value).date().isoformat()
            except (TypeError, ValueError, IndexError):
                try:
                    return dt.date.fromisoformat(value[:10]).isoformat()
                except ValueError:
                    pass
    return ''


def candidate_pdf(links):
    return next((u for u in links if PDF.match(u)), None)


def resolve_pdf(links):
    direct = candidate_pdf(links)
    if direct:
        return direct
    for link in links[:3]:
        p = urllib.parse.urlparse(link)
        if p.hostname not in FDA_HOSTS:
            continue
        if not p.path.startswith('/about-fda/'):
            continue
        response = request(link)
        if 'html' not in response.headers.get('Content-Type', '').lower():
            continue
        soup = BeautifulSoup(response.text, 'html.parser')
        hrefs = [urllib.parse.urljoin(link, a.get('href', '')) for a in soup.select('a[href]')]
        pdf = candidate_pdf(hrefs)
        if pdf:
            return pdf
    return None


def company_name(fields, content):
    match = re.search(r'Firm\s*Name\s*:?\s*(.+?)(?:Record\s*Type|FEI\s*Number|State|Country|Establishment\s*Type|$)', content, re.I)
    if match:
        return match.group(1).strip(' ,.;:-')[:160]
    title = strip_markup(' '.join(fields.get('title', [])))
    return re.split(r'\s[-|]\s|\s+483\s+issued', title, maxsplit=1, flags=re.I)[0][:160].strip()


def monitor():
    if not RECORDS.is_file():
        raise FileNotFoundError('data/records.json missing from GitHub repository')
    existing = json.loads(RECORDS.read_text(encoding='utf-8'))
    known_urls = {x.get('url', '').split('?')[0].rstrip('/') for x in existing}
    report = {'checked_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'source': FEED, 'status': 'not_checked', 'items_in_feed': 0,
              'qualified_items': 0, 'new_records': 0, 'added': [], 'review_needed': [],
              'note': 'Published FDA PDFs only; RSS can omit items and this does not cover all issued 483s.'}
    try:
        result = request(FEED)
        if 'xml' not in result.headers.get('Content-Type', '').lower() and not result.content.lstrip().startswith(b'<?xml'):
            raise RuntimeError('FDA RSS endpoint returned non-XML content')
        items = list(elements(result.content))
        if not items:
            raise RuntimeError('RSS parsed but contained no items; possible format change')
        report['items_in_feed'] = len(items)
        today = dt.datetime.now(dt.timezone.utc).date()
        for fields, links in items:
            content = strip_markup(' '.join(v for vv in fields.values() for v in vv))
            # Require positive geographic, record-type and pharmaceutical evidence.
            if not INDIA.search(content) or not FORM483.search(content) or not MANUFACTURING.search(content):
                continue
            record_date = get_date(fields, content)
            if not record_date or not (DATE_MIN <= dt.date.fromisoformat(record_date) <= today):
                report['review_needed'].append({'title': strip_markup(' '.join(fields.get('title', [])))[:150], 'reason': 'missing/out-of-range record date'})
                continue
            report['qualified_items'] += 1
            try:
                pdf_url = resolve_pdf(links)
            except (requests.RequestException, RuntimeError, ValueError) as exc:
                report['review_needed'].append({'title': fields.get('title', [''])[0][:150], 'reason': 'PDF resolution failed: ' + str(exc)[:160]})
                continue
            if not pdf_url:
                report['review_needed'].append({'title': fields.get('title', [''])[0][:150], 'reason': 'no official FDA PDF link available'})
                continue
            normalized = pdf_url.split('?')[0].rstrip('/')
            if normalized in known_urls:
                continue
            company = company_name(fields, content)
            fei_match = re.search(r'FEI\s*(?:Number|#)?\s*:?\s*(\d{7,12})', content, re.I)
            new_entry = {'type': 'Form 483', 'regulator': 'USFDA', 'company': company,
                         'title': company + ' | Form FDA 483', 'date': record_date,
                         'status': 'Published PDF', 'url': normalized,
                         'source': 'FDA OII FOIA RSS (verify official PDF)',
                         'country': 'India', 'fei': fei_match.group(1) if fei_match else '',
                         'notes': 'Discovered in FDA OII FOIA RSS. Date is record date.'}
            existing.append(new_entry)
            known_urls.add(normalized)
            report['new_records'] += 1
            report['added'].append({'company': company, 'date': record_date, 'url': normalized})
        report['status'] = 'checked'
        existing.sort(key=lambda x: x.get('date', ''), reverse=True)
        RECORDS.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        return report, 0
    except (ET.ParseError, RuntimeError, requests.RequestException, ValueError, OSError) as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)[:350]
        return report, 1
    finally:
        pass


def main():
    report, exit_code = monitor()
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if exit_code:
        print('ERROR: FDA RSS could not be checked; old regulatory records retained.', file=sys.stderr)
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
