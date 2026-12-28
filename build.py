import json
import pathlib
import re

root = pathlib.Path(__file__).resolve().parent
records_path = root / 'data' / 'records.json'
status_path = root / 'data' / 'refresh_status.json'


def _safe_json_embed(obj) -> str:
    raw = json.dumps(obj, ensure_ascii=False)
    return (
        raw.replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('\u2028', '\\u2028')
        .replace('\u2029', '\\u2029')
    )


def _compact_status(status: dict) -> dict:
    compact = {k: v for k, v in status.items() if k != 'added'}
    if isinstance(compact.get('sources'), dict):
        compact['sources'] = {
            k: {sk: sv for sk, sv in v.items() if sk != 'added'} if isinstance(v, dict) else v
            for k, v in compact['sources'].items()
        }
    return compact


records = json.loads(records_path.read_text(encoding='utf-8'))
status = (
    json.loads(status_path.read_text(encoding='utf-8'))
    if status_path.exists()
    else {'checked_utc': None, 'status': 'not_checked', 'sources': {}}
)

replacements = {
    '__DATA__': _safe_json_embed(records),
    '__STATUS__': _safe_json_embed(_compact_status(status)),
}
page = (root / 'template.html').read_text(encoding='utf-8')
page = re.sub(r'__DATA__|__STATUS__', lambda m: replacements[m.group(0)], page)
(root / 'index.html').write_text(page, encoding='utf-8')
print(f'Wrote index.html with {len(records)} records')
