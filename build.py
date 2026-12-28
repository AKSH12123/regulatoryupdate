import json
import pathlib

root = pathlib.Path(__file__).resolve().parent
records_path = root / 'data' / 'records.json'
status_path = root / 'data' / 'refresh_status.json'

records = json.loads(records_path.read_text(encoding='utf-8'))
status = (
    json.loads(status_path.read_text(encoding='utf-8'))
    if status_path.exists()
    else {'checked_utc': None, 'status': 'not_checked', 'sources': {}}
)

page = (root / 'template.html').read_text(encoding='utf-8')
page = page.replace('__DATA__', json.dumps(records, ensure_ascii=False).replace('</', '<\\/'))
page = page.replace('__STATUS__', json.dumps(status, ensure_ascii=False).replace('</', '<\\/'))
(root / 'index.html').write_text(page, encoding='utf-8')
print(f'Wrote index.html with {len(records)} records')
