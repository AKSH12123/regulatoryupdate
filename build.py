import json,pathlib,html
root=pathlib.Path(__file__).resolve().parent
records=json.loads((root/'data/records.json').read_text());status=json.loads((root/'data/refresh_status.json').read_text()) if (root/'data/refresh_status.json').exists() else {'checked_utc':None,'sources':{}}
page=(root/'template.html').read_text()
page=page.replace('__DATA__',json.dumps(records,ensure_ascii=False).replace('</','<\\/')).replace('__STATUS__',json.dumps(status).replace('</','<\\/'))
(root/'index.html').write_text(page)
print('Wrote index.html with',len(records),'records')
