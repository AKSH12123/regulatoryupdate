"""Best-effort official-site discovery; preserves historically verified rows."""
import json, re, sys, datetime, pathlib
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
ROOT=pathlib.Path(__file__).resolve().parent
PATH=ROOT/'data/records.json'
REPORT=ROOT/'data/refresh_status.json'
DATE=datetime.date.today().isoformat()
SOURCES={
 'FDA warning letters':'https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/warning-letters',
 'FDA guidance':'https://www.fda.gov/drugs/guidances-drugs/newly-added-guidance-documents-drugs',
 'FDA guidance search':'https://www.fda.gov/regulatory-information/search-fda-guidance-documents',
 'EU GMP volume 4':'https://health.ec.europa.eu/medicinal-products/eudralex/eudralex-volume-4_en',
 'EU GMP consultations':'https://health.ec.europa.eu/consultations',
 'FDA inspection records':'https://www.fda.gov/about-fda/oii-foia-electronic-reading-room/inspectional-records-and-firm-responses',
}
HEADERS={'User-Agent':'Mozilla/5.0 (compatible; PharmaRegulatoryMonitor/1.0; public links only)'}
session=requests.Session();session.headers.update(HEADERS)
rows=json.loads(PATH.read_text()); known={r['url'].rstrip('/') for r in rows};added=[];errors={};checked={}
def get(url):
 r=session.get(url,timeout=22);r.raise_for_status();return BeautifulSoup(r.text,'html.parser')
def add(row):
 u=row.get('url','').rstrip('/')
 if not u or u in known: return
 known.add(u);rows.append(row);added.append({'type':row['type'],'title':row['title']})
def date_from(text):
 # Strongly prefer dates embedded in FDA URL (MMDDYYYY).
 m=re.search(r'(?:-|/)(0[1-9]|1[0-2])([0-3][0-9])(20\d{2})(?:$|[/?#-])',text)
 if m:
  try:return datetime.date(int(m[3]),int(m[1]),int(m[2])).isoformat()
  except ValueError:pass
 m=re.search(r'(20\d{2})[-/](\d{2})[-/](\d{2})',text)
 return m.group(0).replace('/','-') if m else ''
def links(soup,base):
 for a in soup.select('main a[href], article a[href], .region-content a[href]'):
  href=urljoin(base,a['href'].split('#')[0]);text=a.get_text(' ',strip=True)
  if href.startswith('https://') and text:yield text,href

def discover_warning():
 base=SOURCES['FDA warning letters']; count=0
 for page in range(0,16):
  url=base if not page else base+'?page='+str(page)
  try:soup=get(url)
  except Exception as e:
   if page==0:raise
   break
  found=0
  for title,href in links(soup,url):
   if '/warning-letters/' not in href or '/warning-letters/'==urlparse(href).path[-17:]:continue
   dt=date_from(href)
   if not dt or dt<'2024-01-01' or dt>DATE:continue
   if href.rstrip('/') in known:continue
   # Verify recipient country and drug product on individual FDA page.
   try:
    detail=get(href); body=detail.get_text(' ',strip=True)
    if not re.search(r'\bIndia\b',body,re.I):continue
    if not re.search(r'(Product:\s*Drugs|drug manufacturing|active pharmaceutical ingredients|CGMP|current good manufacturing)',body,re.I):continue
   except Exception:continue
   company=title.split(' - ')[0].strip()
   add(dict(type='Warning Letter',regulator='USFDA',company=company,title=title,date=dt,status='Issued',url=href,source='FDA verified warning letter page',country='India'))
   found+=1
  count+=found
 return count

def discover_guidance():
 # Only add links for which dates/status can be verified from linked document page.
 base=SOURCES['FDA guidance'];soup=get(base);n=0
 for title,href in links(soup,base):
  if '/search-fda-guidance-documents/' not in href or href.rstrip('/') in known:continue
  try:
   detail=get(href);text=detail.get_text(' ',strip=True)
   status='Draft' if re.search(r'\bDraft (?:Level|Guidance|Guidance Document)\b',text[:2600],re.I) else ('Final' if re.search(r'\bFinal (?:Level|Guidance)\b',text[:2600],re.I) else 'Needs review')
   # Do not invent issue dates: use page meta if parsable, else leave blank.
   meta=detail.select_one('meta[property="article:published_time"],meta[name="dcterms.created"]')
   dt=(meta.get('content','')[:10] if meta else '')
   if not re.fullmatch(r'20\d{2}-\d\d-\d\d',dt):dt=''
   heading=detail.find('h1');label=heading.get_text(' ',strip=True) if heading else title
   add(dict(type='Guideline',regulator='USFDA',company='',title=label,date=dt,status=status,url=href,source='FDA guidance; verify date/status on page',country=''));n+=1
  except Exception:continue
 return n

def discover_eu():
 base=SOURCES['EU GMP volume 4'];soup=get(base);n=0
 for title,href in links(soup,base):
  if not any(x in title.lower() for x in ('chapter','annex','guideline','quality','active substances','site master file')):continue
  if not ('health.ec.europa.eu' in urlparse(href).netloc):continue
  if href.rstrip('/') in known:continue
  # Volume 4 is an effective document catalogue; links to PDFs may be historical.
  add(dict(type='Guideline',regulator='EU GMP',company='',title=title[:220],date='',status='Listed in Volume 4 (verify effective date)',url=href,source='European Commission Volume 4',country=''));n+=1
 return n

def discover_483():
 base=SOURCES['FDA inspection records'];soup=get(base);n=0
 for name,href in links(soup,base):
  if not re.search(r'\b483\b',name) or not re.search(r'\bIndia\b',name,re.I):continue
  dt=date_from(name+' '+href)
  if not dt or dt<'2024-01-01':continue
  add(dict(type='Form 483',regulator='USFDA',company=name.split(',')[0],title=name,date=dt,status='Published record',url=href,source='FDA reading room',country='India'));n+=1
 return n
for name,fn in [('FDA warning letters',discover_warning),('FDA guidance',discover_guidance),('EU GMP volume 4',discover_eu),('FDA inspection records',discover_483)]:
 try:checked[name]={'ok':True,'new':fn()}
 except Exception as exc:
  checked[name]={'ok':False,'message':str(exc)[:180]};errors[name]=str(exc)[:180]
rows.sort(key=lambda r:r.get('date',''),reverse=True)
PATH.write_text(json.dumps(rows,indent=2,ensure_ascii=False)+'\n')
REPORT.write_text(json.dumps({'checked_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'sources':checked,'added':added,'warning':'Form 483 data cannot be comprehensive from public pages; no complete real-time public Form 483 feed.'},indent=2))
print(json.dumps({'total':len(rows),'added':len(added),'errors':errors},indent=2))
# Non-zero when every source failed, to avoid falsely claiming automatic success.
if not any(s['ok'] for s in checked.values()):sys.exit(1)
