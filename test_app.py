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


def test_synthetic_catalogue_chart_and_exact_export(monkeypatch, tmp_path):
 from app import seed_preview, init
 import core
 monkeypatch.setattr(core, 'DB_PATH', tmp_path/'fixture.db')
 init()
 seed_preview('https://preview.example.test')
 seed_preview('https://preview.example.test')
 c=TestClient(app)
 catalogue=c.get('/?category=Environment').text
 assert 'Fictional district readings' in catalogue and 'School library sample' not in catalogue
 assert '1 dataset found' in catalogue
 assert 'No datasets match' in c.get('/?q=not-here').text
 detail=c.get('/data/1?field=district&value=Demo%20North')
 assert detail.status_code==200 and '2 matching records' in detail.text
 assert 'CC0-1.0' in detail.text and 'A fictional district label.' in detail.text
 assert 'Demo South' not in detail.text
 exact=c.get('/data/1/export.csv?field=district&value=Demo%20South')
 assert 'Demo South,29' in exact.text and 'Demo North' not in exact.text
 chart=c.get('/data/1/chart?group=district')
 assert chart.status_code==200 and '<caption>Chart values</caption>' in chart.text
 assert '<th scope="row">Demo North</th><td>2</td>' in chart.text
 assert '<th scope="row">Demo South</th><td>1</td>' in chart.text
 assert c.get('/data/1?field=madeup&value=x').status_code==422
 assert c.get('/data/1/chart?group=madeup').status_code==422
 assert c.get('/data/1/chart?q=invisible').status_code==200


def test_csv_import_rejects_ambiguous_rows_and_urls(monkeypatch, tmp_path):
 import pytest
 import core
 from app import init
 monkeypatch.setattr(core, 'DB_PATH', tmp_path/'invalid.db')
 init()
 f=tmp_path/'duplicate.csv'
 f.write_text('district,district\nNorth,South\n')
 with pytest.raises(ValueError,match='unique'):
  import_csv(f,'Bad sample','Publisher','https://example.test')
 f.write_text('district,reading\nNorth,2\nSouth\n')
 with pytest.raises(ValueError,match='must match'):
  import_csv(f,'Bad sample','Publisher','https://example.test')
 with pytest.raises(ValueError,match='HTTP'):
  import_csv(f,'Bad link','Publisher','https://pretend.test@malicious.invalid')
 assert 'No datasets have been imported yet.' in TestClient(app).get('/').text
