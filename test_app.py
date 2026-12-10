import os,tempfile
from pathlib import Path
from fastapi.testclient import TestClient
os.environ['APP_DB']=str(Path(tempfile.mkdtemp())/'data.db')
from app import app,import_csv

def test_import_and_search():
 c=TestClient(app)
 f=Path(tempfile.mkdtemp())/'sample.csv'
 f.write_text('Region,Count\nGreater Accra,10\nAshanti,20\n',encoding='utf8')
 assert import_csv(f,'Demonstration counts','Test publication','https://example.org/public-data')==2
 assert 'Demonstration counts' in c.get('/').text
 r=c.get('/data/1?q=Ashanti')
 assert r.status_code==200 and 'Ashanti' in r.text and 'Greater Accra' not in r.text
 assert c.get('/data/1?page_num=-5').status_code==422
 assert c.get('/data/99').status_code==404


def test_safe_export_and_literal_search():
 from app import spreadsheet_cell
 c=TestClient(app)
 f=Path(tempfile.mkdtemp())/'cells.csv'
 f.write_text('Region,Note\nAccra 90%,=2+2\nKumasi_1,safe\n',encoding='utf-8')
 assert import_csv(f,'Export demo','Test data','https://example.org/export') == 2
 r=c.get('/data/2?q=90%')
 assert r.status_code==200 and 'Accra 90%' in r.text and 'Kumasi_1' not in r.text
 assert 'Download matching records as CSV' in r.text
 r2=c.get('/data/2?q=_1')
 assert 'Kumasi_1' in r2.text and 'Accra 90%' not in r2.text
 export=c.get('/data/2/export.csv?q=90%25')
 assert export.status_code==200
 assert 'attachment; filename="dataset-2.csv"' == export.headers['content-disposition']
 assert 'Region,Note' in export.text and 'Kumasi_1' not in export.text
 assert "'=2+2" in export.text  # no spreadsheet formula execution
 assert spreadsheet_cell('=HYPERLINK("https://bad.invalid")').startswith("'=")
 assert c.get('/data/404/export.csv').status_code == 404
 assert c.get('/data/2/export.csv?q='+('a'*101)).status_code==422
