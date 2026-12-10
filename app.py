"""Source-attributed CSV importer and searchable paginated HTML data viewer."""
import csv
import io
import json
import sys
from urllib.parse import urlencode
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse
from core import db,e,page,bind_static
TITLE='Public Data Explorer'
app=FastAPI(title=TITLE,docs_url=None,redoc_url=None,openapi_url=None)
bind_static(app)

def init():
 with db() as c:
  c.execute('CREATE TABLE IF NOT EXISTS datasets(id INTEGER PRIMARY KEY,title TEXT NOT NULL,source TEXT NOT NULL,source_url TEXT NOT NULL,columns_json TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY,dataset_id INTEGER NOT NULL,data_json TEXT NOT NULL,search_text TEXT NOT NULL)')
  c.execute('CREATE INDEX IF NOT EXISTS records_by_dataset ON records(dataset_id,id)')
init()

def search_pattern(q):
 # Treat % and _ as ordinary text, not SQLite LIKE wildcards.
 escaped=q.lower().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
 return '%'+escaped+'%'

def spreadsheet_cell(v):
 # Prevent exported CSV cells from being interpreted as spreadsheet formulas.
 # Preserve the original visible value for ordinary cells.
 value=str(v)
 if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')):
  return "'"+value
 return value

def import_csv(path,title,source,source_url):
 if not source_url.startswith(('https://','http://')):raise ValueError('Use a valid source URL')
 path=Path(path)
 if path.stat().st_size>10_000_000:raise ValueError('Limit each import to 10 MB')
 with path.open(newline='',encoding='utf-8-sig') as inp:
  reader=csv.DictReader(inp)
  cols=reader.fieldnames or []
  if not cols or len(cols)>20 or any(not col or len(col)>90 for col in cols):raise ValueError('CSV needs 1–20 short column headers')
  with db() as c:
   cur=c.execute('INSERT INTO datasets(title,source,source_url,columns_json) VALUES(?,?,?,?)',(title,source,source_url,json.dumps(cols)))
   n=0
   for row in reader:
    if n>=20_000:raise ValueError('Import limit exceeded')
    data=[str(row.get(col) or '')[:300] for col in cols]
    c.execute('INSERT INTO records(dataset_id,data_json,search_text) VALUES(?,?,?)',(cur.lastrowid,json.dumps(data), ' '.join(data).lower()))
    n+=1
 return n

@app.get('/')
def home():
 with db() as c: rows=c.execute('SELECT d.*, (SELECT COUNT(*) FROM records r WHERE r.dataset_id=d.id) AS total FROM datasets d ORDER BY d.id DESC LIMIT 30').fetchall()
 cards=''.join(f'<article class="panel"><h2><a href="/data/{x["id"]}">{e(x["title"])}</a></h2><p>Source: {e(x["source"])}</p><p>{x["total"]} records</p></article>' for x in rows)
 return page('Datasets','<h1>Explore public data</h1><p>Browse datasets with source attribution. Datasets are imported by maintainers and are not necessarily official statistics.</p>'+('<div class="grid">'+cards+'</div>' if cards else '<p>No datasets have been imported yet.</p>'),app_title=TITLE)

@app.get('/data/{id}')
def dataset(id:int,request:Request,page_num:int=1,q:str=''):
 if page_num<1 or page_num>10000 or len(q)>100:raise HTTPException(422,'Invalid page or search term')
 with db() as c:
  data=c.execute('SELECT * FROM datasets WHERE id=?',(id,)).fetchone()
  if not data:raise HTTPException(404)
  cols=json.loads(data['columns_json']);term=search_pattern(q);offset=(page_num-1)*25
  rows=c.execute("SELECT data_json FROM records WHERE dataset_id=? AND search_text LIKE ? ESCAPE '\\' ORDER BY id LIMIT 25 OFFSET ?",(id,term,offset)).fetchall()
  total=c.execute("SELECT COUNT(*) FROM records WHERE dataset_id=? AND search_text LIKE ? ESCAPE '\\'",(id,term)).fetchone()[0]
 head=''.join(f'<th scope="col">{e(col)}</th>' for col in cols)
 body_rows=''.join('<tr>'+''.join(f'<td>{e(value)}</td>' for value in json.loads(r['data_json']))+'</tr>' for r in rows)
 table=f'<div class="table-scroll"><table class="ggds-table"><caption>{e(data["title"])} — matching records</caption><thead><tr>{head}</tr></thead><tbody>{body_rows}</tbody></table></div>' if rows else '<p>No matching records.</p>'
 prev=f'<a href="/data/{id}?{e(urlencode({"q":q,"page_num":page_num-1}))}">Previous page</a>' if page_num>1 else ''
 nex=f'<a href="/data/{id}?{e(urlencode({"q":q,"page_num":page_num+1}))}">Next page</a>' if offset+len(rows)<total else ''
 main=f'''<h1>{e(data['title'])}</h1><p><strong>Published source:</strong> <a href="{e(data['source_url'])}" rel="noopener noreferrer">{e(data['source'])}</a></p><form method="get" class="panel"><label class="ggds-label" for="q">Search this dataset</label><input class="ggds-input" id="q" name="q" value="{e(q)}" maxlength="100"><button type="submit" class="ggds-button">Search</button></form><p>{total} matching records; page {page_num}</p>{table}<p><a href="/data/{id}/export.csv?{e(urlencode({'q':q}))}">Download matching records as CSV</a></p><nav aria-label="Pagination">{prev} &nbsp; {nex}</nav>'''
 return page('Explore dataset',main,app_title=TITLE)

@app.get('/data/{id}/export.csv')
def export_csv(id:int,q:str=''):
 if len(q)>100:raise HTTPException(422,'Search too long')
 with db() as c:
  data=c.execute('SELECT columns_json FROM datasets WHERE id=?',(id,)).fetchone()
  if not data:raise HTTPException(404)
  columns=json.loads(data['columns_json'])
 def lines():
  stream=io.StringIO()
  writer=csv.writer(stream)
  def line(values):
   stream.seek(0)
   stream.truncate(0)
   writer.writerow([spreadsheet_cell(v) for v in values])
   return stream.getvalue().encode('utf-8')
  # The source CSV has up to 20,000 rows by importer policy; stream in batches.
  yield b'\xef\xbb\xbf'  # UTF-8 BOM improves compatibility with spreadsheet software
  yield line(columns)
  with db() as c:
   cur=c.execute("SELECT data_json FROM records WHERE dataset_id=? AND search_text LIKE ? ESCAPE '\\' ORDER BY id",(id,search_pattern(q)))
   while True:
    rows=cur.fetchmany(200)
    if not rows:break
    for row in rows:
     yield line(json.loads(row['data_json']))
 return StreamingResponse(lines(),media_type='text/csv; charset=utf-8',headers={
  'Content-Disposition':f'attachment; filename="dataset-{id}.csv"',
  'Cache-Control':'no-store',
  'X-Content-Type-Options':'nosniff'
 })

if __name__=='__main__' and len(sys.argv)>=2:
 if sys.argv[1]=='import' and len(sys.argv)==6:
  print('Imported',import_csv(*sys.argv[2:6]),'records')
 else:print('Usage: python app.py import FILE.csv TITLE SOURCE SOURCE_URL')
