"""HTML-first catalogue, bounded record exploration, and traceable CSV imports."""
import csv
import io
import json
import sys
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from core import db, e, page, bind_static

TITLE = "Public Data Explorer"
CATEGORIES = ("Civic infrastructure", "Education", "Environment", "Other")
RECORDS_PER_PAGE = 25
CATALOGUE_PER_PAGE = 12
RECORD_LIMIT = 20_000
METADATA = {
    "category": "Other", "description": "", "licence": "", "cadence": "", "period": "",
    "updated": "", "dictionary_json": "{}", "synthetic": 0,
}
app = FastAPI(title=TITLE, docs_url=None, redoc_url=None, openapi_url=None)
bind_static(app)


def init():
    with db() as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS datasets (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL,
            source_url TEXT NOT NULL, columns_json TEXT NOT NULL)""")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(datasets)")}
        for name, fallback in METADATA.items():
            if name not in columns:
                column_type = "INTEGER" if isinstance(fallback, int) else "TEXT"
                default = str(fallback) if isinstance(fallback, int) else "'" + fallback + "'"
                connection.execute(f"ALTER TABLE datasets ADD COLUMN {name} {column_type} NOT NULL DEFAULT {default}")
        connection.execute("""CREATE TABLE IF NOT EXISTS records (
            id INTEGER PRIMARY KEY, dataset_id INTEGER NOT NULL, data_json TEXT NOT NULL, search_text TEXT NOT NULL)""")
        connection.execute("CREATE INDEX IF NOT EXISTS records_by_dataset ON records(dataset_id,id)")


init()


def search_pattern(query):
    return "%" + query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def spreadsheet_cell(value):
    value = str(value)
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def valid_url(value):
    try:
        parsed = urlsplit(value)
        return (parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username
                and not parsed.password and not any(ord(c) < 33 or c == "\\" for c in value))
    except ValueError:
        return False


def write_catalogue(title, source, source_url, columns, rows, metadata=None):
    metadata = metadata or {}
    if not valid_url(source_url):
        raise ValueError("The source URL must be a valid HTTP(S) address")
    if (not columns or len(set(columns)) != len(columns) or len(columns) > 20
            or any(not col.strip() or len(col) > 90 for col in columns)):
        raise ValueError("CSV needs 1–20 unique, short column headers")
    if not title.strip() or len(title) > 160 or not source.strip() or len(source) > 120 or len(source_url) > 1024:
        raise ValueError("Provide a title, source and source URL within metadata limits")
    category = metadata.get("category", "Other")
    if category not in CATEGORIES:
        raise ValueError("Unknown category")
    dictionary = metadata.get("dictionary", {})
    if not isinstance(dictionary, dict) or any(k not in columns or not isinstance(v, str) or len(v) > 300
                                               for k, v in dictionary.items()):
        raise ValueError("The data dictionary must describe existing fields")
    if any(not isinstance(metadata.get(k, ""), str) or len(metadata.get(k, "")) > 600
           for k in ("description", "licence", "cadence", "period", "updated")):
        raise ValueError("Invalid or overlong provenance metadata")
    values = (title, source, source_url, json.dumps(columns), category, metadata.get("description", ""),
              metadata.get("licence", ""), metadata.get("cadence", ""), metadata.get("period", ""),
              metadata.get("updated", ""), json.dumps(dictionary), int(metadata.get("synthetic") is True))
    count = 0
    with db() as connection:
        result = connection.execute("""INSERT INTO datasets
            (title,source,source_url,columns_json,category,description,licence,cadence,period,updated,dictionary_json,synthetic)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        dataset_id = result.lastrowid
        for row in rows:
            if count >= RECORD_LIMIT:
                raise ValueError("Import limit exceeded")
            data = [str(value or "")[:300] for value in row]
            if len(data) != len(columns):
                raise ValueError("Each CSV row must match its header")
            connection.execute("INSERT INTO records(dataset_id,data_json,search_text) VALUES(?,?,?)",
                               (dataset_id, json.dumps(data), " ".join(data).lower()))
            count += 1
    return count


def import_csv(path, title, source, source_url, metadata=None):
    path = Path(path)
    if path.stat().st_size > 10_000_000:
        raise ValueError("Limit each import to 10 MB")
    with path.open(newline="", encoding="utf-8-sig") as source_file:
        reader = csv.reader(source_file)
        return write_catalogue(title, source, source_url, next(reader, []), reader, metadata)


def seed_preview(origin):
    """Populate only an empty, explicitly synthetic preview store."""
    with db() as connection:
        if connection.execute("SELECT 1 FROM datasets LIMIT 1").fetchone():
            return
    source = "GGDS Labs synthetic fixtures"
    url = origin.rstrip("/") + "/fixtures/"
    for title, category, description, columns, rows, dictionary in (
        ("Fictional district readings", "Environment",
         "Compare sample readings across invented districts and try a filtered download.",
         ["district", "reading"], [("Demo North", "14"), ("Demo South", "29"), ("Demo North", "17")],
         {"district": "A fictional district label.", "reading": "A made-up reading in arbitrary units; not a sensor measurement."}),
        ("School library sample", "Education",
         "Inspect a sample inventory with book counts and operating days across three mock districts.",
         ["district", "library", "books", "opening_days"],
         [("Demo West", "Paperbird Library", "110", "4"), ("Demo South", "Beacon Library", "225", "6"),
          ("Demo North", "Pencil Library", "77", "3"), ("Demo West", "Open Shelf", "190", "5")],
         {"district": "An invented administrative area.", "library": "Fictional facility name.",
          "books": "Illustrative integer stock count.", "opening_days": "Sample operating days per week."}),
        ("Neighbourhood walkway sample", "Civic infrastructure",
         "Explore fictional walkability observations across routes and inspection categories.",
         ["district", "route", "surface", "observations"],
         [("Demo North", "Civic Lane", "Mixed", "4"), ("Demo South", "Green Lane", "Paved", "7"),
          ("Demo West", "Market Path", "Unpaved", "3"), ("Demo North", "Depot Link", "Paved", "9")],
         {"district": "A district in the demo, not a geographic reference.", "route": "An invented street or path.",
          "surface": "Illustrative pathway classification.", "observations": "Number of made-up observations."}),
    ):
        write_catalogue(title, source, url, columns, rows, {
            "category": category, "description": description, "licence": "CC0-1.0 (synthetic sample records)",
            "cadence": "Fixed test fixture", "period": "Demonstration only", "updated": "Not applicable",
            "synthetic": True, "dictionary": dictionary,
        })


def parse_options(query, page_num):
    if len(query) > 100 or not 1 <= page_num <= 10000:
        raise HTTPException(422, "Use at most 100 characters and a positive page number.")


def pagination(path, options, page_num, total, per_page):
    if total <= per_page and page_num <= 1:
        return ""
    items = []
    for show, jump, name in ((page_num > 1, page_num - 1, "Previous page"),
                              (page_num * per_page < total, page_num + 1, "Next page")):
        if show:
            url = path + "?" + urlencode({**options, "page_num": jump})
            items.append(f'<a href="{e(url)}">{name}</a>')
    return '<nav class="pagination" aria-label="Pagination">' + "".join(items) + "</nav>"


def card(row):
    note = '<span class="evidence">Synthetic</span>' if row["synthetic"] else ""
    return f"""<article class="catalogue-card">
<p class="eyebrow">{e(row['category'])}</p><h3><a href="/data/{row['id']}">{e(row['title'])}</a></h3>
<p>{e(row['description'] or "Browse the records, source and field names in this dataset.")}</p>
<p class="card-meta"><strong>{row['total']:,}</strong> records <span aria-hidden="true">·</span> {e(row['source'])}</p>{note}</article>"""


@app.get("/")
def home(q: str = "", category: str = "", page_num: int = 1):
    parse_options(q, page_num)
    if category and category not in CATEGORIES:
        raise HTTPException(422, "Choose a category from the catalogue.")
    args = (search_pattern(q),) * 3 + (category, category)
    scope = """WHERE (LOWER(d.title) LIKE ? ESCAPE '\\' OR LOWER(d.source) LIKE ? ESCAPE '\\'
        OR LOWER(d.description) LIKE ? ESCAPE '\\') AND (d.category=? OR ?='')"""
    with db() as connection:
        total = connection.execute(f"SELECT COUNT(*) FROM datasets d {scope}", args).fetchone()[0]
        rows = connection.execute(f"""SELECT d.*,
            (SELECT COUNT(*) FROM records r WHERE r.dataset_id=d.id) AS total
            FROM datasets d {scope} ORDER BY d.id LIMIT ? OFFSET ?""",
            (*args, CATALOGUE_PER_PAGE, (page_num - 1) * CATALOGUE_PER_PAGE)).fetchall()
        summary = connection.execute("""SELECT COUNT(*) AS datasets, COUNT(DISTINCT category) AS categories,
                                        COALESCE(SUM(synthetic),0) AS samples FROM datasets""").fetchone()
        categories = dict(connection.execute("SELECT category, COUNT(*) FROM datasets GROUP BY category"))
    options = "".join(f'<option value="{e(x)}"{" selected" if x == category else ""}>{e(x)}</option>'
                      for x in CATEGORIES if x in categories or x == category)
    stats = [(summary["datasets"], "Datasets in the catalogue"), (summary["categories"], "Topics represented"),
             (summary["samples"], "Labelled synthetic datasets")]
    numbers = "".join(f"<div><dt>{label}</dt><dd>{num:,}</dd></div>" for num, label in stats)
    topics = "".join(f'<li><a href="/?{e(urlencode({"category": name}))}">{e(name)} <span>{count}</span></a></li>'
                     for name, count in categories.items())
    if rows:
        content = '<div class="catalogue-grid">' + "".join(card(row) for row in rows) + '</div>'
    elif q or category:
        content = '<div class="empty-state"><h3>No datasets match</h3><p>Try a shorter search or <a href="/">clear the filters</a>.</p></div>'
    else:
        content = '<div class="empty-state"><h3>No datasets have been imported yet.</h3><p>Use the documented maintainer import to publish a source-attributed dataset.</p></div>'
    body = f"""<section class="explorer-hero"><p class="eyebrow">Community Labs / Data catalogue</p>
<h1>Explore public data</h1><p>Find datasets, see where the numbers come from, and take just the records you need.</p>
<dl class="summary">{numbers}</dl></section>
<div class="overview"><aside class="topic-panel" aria-labelledby="topics-heading"><h2 id="topics-heading">Browse topics</h2>
<ul class="topic-list"><li><a href="/">All datasets <span>{summary['datasets']}</span></a></li>{topics}</ul>
<details><summary>How to read this catalogue</summary><p>Use the source and licence on each dataset to judge whether it fits your work. Synthetic fixtures are for testing, not decision-making.</p></details></aside>
<section aria-labelledby="catalogue-heading" class="catalogue"><h2 id="catalogue-heading">Dataset catalogue</h2>
<form method="get" class="catalogue-tools"><div><label class="ggds-label" for="q">Find a dataset</label><input type="search" class="ggds-input" id="q" name="q" value="{e(q)}" maxlength="100" placeholder="Try education or readings"></div>
<div><label class="ggds-label" for="category">Topic</label><select class="ggds-select" id="category" name="category"><option value="">All topics</option>{options}</select></div>
<button type="submit" class="ggds-button">Find datasets</button></form>
<p class="hint">{total:,} {'dataset' if total == 1 else 'datasets'} found</p>{content}
{pagination('/', {'q': q, 'category': category}, page_num, total, CATALOGUE_PER_PAGE)}</section></div>"""
    return page("Dataset catalogue", body, app_title=TITLE)


@app.get("/fixtures/")
def fixture_notes():
    return page("Synthetic fixtures", """<section class="dataset-hero"><h1>Synthetic fixture sources</h1>
<p>GGDS Community Labs made up these records to test catalogue filters, charts and safe exports. They do not represent real districts or observations.</p>
<p>Sample record values are offered under CC0-1.0. The GGDS design tokens and components retain their own terms.</p></section>
<p><a href="/">Return to the catalogue</a></p>""", app_title=TITLE)


def record_filters(columns, dataset_id, q, field, value):
    terms = ["dataset_id=?", "search_text LIKE ? ESCAPE '\\'"]
    args = [dataset_id, search_pattern(q)]
    if field and field not in columns:
        raise HTTPException(422, "Choose a field from the dataset.")
    if len(value) > 300 or (value and not field):
        raise HTTPException(422, "Choose a field and use an exact value of up to 300 characters.")
    if value:
        terms.append("LOWER(json_extract(data_json, ?)) = LOWER(?)")
        args.extend((f"$[{columns.index(field)}]", value))
    return " AND ".join(terms), args


def get_dataset(connection, dataset_id):
    data = connection.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    if not data:
        raise HTTPException(404, "That dataset is not in this catalogue.")
    return data, json.loads(data["columns_json"])


def provenance(data, columns):
    source_link = e(data["source"])
    if valid_url(data["source_url"]):
        source_link = f'<a href="{e(data["source_url"])}" rel="noopener noreferrer">{source_link}</a>'
    facts = [
        ("Source", source_link), ("Licence", e(data["licence"] or "Not supplied by the publisher")),
        ("Update cadence", e(data["cadence"] or "Not supplied")), ("Coverage", e(data["period"] or "Not supplied")),
        ("Last updated", e(data["updated"] or "Not supplied")),
    ]
    dictionary = json.loads(data["dictionary_json"])
    fields = "".join(f"<div><dt>{e(col)}</dt><dd>{e(dictionary.get(col) or 'Field description not supplied.')}</dd></div>"
                     for col in columns)
    return ('<details class="data-disclosure" open><summary>Source and reuse</summary><dl class="facts">'
            + "".join(f"<div><dt>{label}</dt><dd>{content}</dd></div>" for label, content in facts)
            + '</dl></details><details class="data-disclosure"><summary>Data dictionary</summary><dl class="facts">'
            + fields + "</dl></details>")


@app.get("/data/{id}")
def dataset(id: int, page_num: int = 1, q: str = "", field: str = "", value: str = ""):
    parse_options(q, page_num)
    with db() as connection:
        data, columns = get_dataset(connection, id)
        predicate, args = record_filters(columns, id, q, field, value)
        rows = connection.execute(f"SELECT data_json FROM records WHERE {predicate} ORDER BY id LIMIT ? OFFSET ?",
                                  (*args, RECORDS_PER_PAGE, (page_num - 1) * RECORDS_PER_PAGE)).fetchall()
        total = connection.execute(f"SELECT COUNT(*) FROM records WHERE {predicate}", args).fetchone()[0]
        related = connection.execute("SELECT id,title FROM datasets WHERE category=? AND id!=? ORDER BY id LIMIT 3",
                                     (data["category"], id)).fetchall()
    options = {"q": q, "field": field, "value": value}
    query = e(urlencode(options))
    title = e(data["title"])
    heading = "".join(f'<th scope="col">{e(col)}</th>' for col in columns)
    row_data = "".join("<tr>" + "".join(f"<td>{e(value)}</td>" for value in json.loads(row["data_json"]))
                       + "</tr>" for row in rows)
    table = (f'<div class="table-scroll" role="region" aria-label="Dataset records" tabindex="0"><table class="ggds-table">'
             f'<caption>{title} · matching records</caption><thead><tr>{heading}</tr></thead><tbody>{row_data}</tbody>'
             '</table></div>') if rows else (
             f'<div class="empty-state"><h3>{"No matching records." if total == 0 else "This page has no records."}</h3>'
             f'<p>Check the search terms or <a href="/data/{id}">reset this table</a>.</p></div>')
    column_options = "".join(f'<option value="{e(col)}"{" selected" if col == field else ""}>{e(col)}</option>' for col in columns)
    evidence = '<p class="evidence">Synthetic fixture · Not official statistics</p>' if data["synthetic"] else ""
    links = "".join(f'<li><a href="/data/{row["id"]}">{e(row["title"])}</a></li>' for row in related)
    main = f"""<p class="crumb"><a href="/">Dataset catalogue</a> <span aria-hidden="true">/</span> {e(data['category'])}</p>
<section class="dataset-hero"><p class="eyebrow">Dataset overview</p><h1>{title}</h1>
<p>{e(data['description'] or 'Browse and filter the records in this source-attributed dataset.')}</p>{evidence}</section>
<div class="detail-layout"><section class="records" aria-labelledby="records-heading"><div class="section-head">
<div><p class="eyebrow">Explore records</p><h2 id="records-heading">Records table</h2></div>
<a class="sub-action" href="/data/{id}/chart?{query}">Chart record counts</a></div>
<form method="get" class="record-tools"><div><label class="ggds-label" for="q">Search this dataset</label><input type="search" class="ggds-input" id="q" name="q" value="{e(q)}" maxlength="100"></div>
<div><label class="ggds-label" for="field">Exact-match field</label><select class="ggds-select" id="field" name="field"><option value="">Choose a field</option>{column_options}</select></div>
<div><label class="ggds-label" for="value">Exact value</label><input class="ggds-input" id="value" name="value" value="{e(value)}" maxlength="300"></div>
<button type="submit" class="ggds-button">Search</button></form>
<p class="hint">{total:,} matching records; page {page_num}.</p>{table}
{pagination('/data/' + str(id), options, page_num, total, RECORDS_PER_PAGE)}
<p><a href="/data/{id}/export.csv?{query}">Download matching records as CSV</a></p>
</section><aside class="provenance" aria-label="About this dataset">{provenance(data, columns)}
{'<section class="related"><h2>Related datasets</h2><ul>' + links + '</ul></section>' if links else ''}</aside></div>"""
    return page("Explore dataset", main, app_title=TITLE)


@app.get("/data/{id}/chart")
def chart(id: int, q: str = "", field: str = "", value: str = "", group: str = ""):
    parse_options(q, 1)
    with db() as connection:
        data, columns = get_dataset(connection, id)
        group = group or columns[0]
        if group not in columns:
            raise HTTPException(422, "Choose a group field from the dataset.")
        predicate, args = record_filters(columns, id, q, field, value)
        groups = connection.execute(f"""WITH hits AS (
            SELECT COALESCE(NULLIF(json_extract(data_json, ?), ''), '— Missing —') AS label
            FROM records WHERE {predicate})
            SELECT label, COUNT(*) AS number, SUM(COUNT(*)) OVER () AS total
            FROM hits GROUP BY label ORDER BY number DESC, label LIMIT 12""",
            (f"$[{columns.index(group)}]", *args)).fetchall()
    options = {"q": q, "field": field, "value": value}
    back = e(urlencode(options))
    group_options = "".join(f'<option value="{e(col)}"{" selected" if col == group else ""}>{e(col)}</option>'
                            for col in columns)
    hidden = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">' for k, v in options.items())
    maximum = max([row["number"] for row in groups], default=1)
    bars = "".join(f"""<li><span>{e(row['label'])}</span><div class="bar-track">
<svg viewBox="0 0 100 10" preserveAspectRatio="none" focusable="false"><rect width="{max(1, round(row['number'] * 100 / maximum))}" height="10"/></svg>
</div><strong>{row['number']:,}</strong></li>""" for row in groups)
    accessible = "".join(f'<tr><th scope="row">{e(row["label"])}</th><td>{row["number"]:,}</td></tr>' for row in groups)
    table = '<div class="table-scroll"><table class="ggds-table"><caption>Chart values</caption><thead><tr><th scope="col">Group</th><th scope="col">Records</th></tr></thead><tbody>' + accessible + '</tbody></table></div>'
    summary = f'{groups[0]["total"]:,} records across all matching groups; up to 12 groups shown.' if groups else "No matching records to chart."
    body = f"""<p class="crumb"><a href="/data/{id}?{back}">Back to filtered records</a></p><section class="dataset-hero">
<p class="eyebrow">Compare groups</p><h1>Chart record counts</h1><p>{e(data['title'])}. {summary}</p></section>
<form method="get" class="catalogue-tools chart-tools">{hidden}<div><label class="ggds-label" for="group">Group records by</label>
<select class="ggds-select" id="group" name="group">{group_options}</select></div><button type="submit" class="ggds-button">Update chart</button></form>
<section class="chart-panel" aria-label="Count comparison">
{('<ol class="bar-chart" aria-hidden="true">' + bars + '</ol>' + table) if groups else '<p class="empty-state">Use a different filter to see a distribution.</p>'}
</section>"""
    return page("Chart record counts", body, app_title=TITLE)


@app.get("/data/{id}/export.csv")
def export_csv(id: int, q: str = "", field: str = "", value: str = ""):
    parse_options(q, 1)
    with db() as connection:
        _, columns = get_dataset(connection, id)
        predicate, args = record_filters(columns, id, q, field, value)

    def lines():
        stream = io.StringIO()
        writer = csv.writer(stream)

        def line(values):
            stream.seek(0)
            stream.truncate(0)
            writer.writerow([spreadsheet_cell(v) for v in values])
            return stream.getvalue().encode("utf-8")

        yield b"\xef\xbb\xbf"
        yield line(columns)
        with db() as connection:
            cursor = connection.execute(f"SELECT data_json FROM records WHERE {predicate} ORDER BY id LIMIT ?",
                                        (*args, RECORD_LIMIT))
            while rows := cursor.fetchmany(200):
                for row in rows:
                    yield line(json.loads(row["data_json"]))

    return StreamingResponse(lines(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="dataset-{id}.csv"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


@app.exception_handler(HTTPException)
def readable_error(request: Request, exc: HTTPException):
    result = page("Dataset unavailable" if exc.status_code == 404 else "Check your filters",
                  f'<section class="empty-state"><h1>{"Dataset unavailable" if exc.status_code == 404 else "Check your filters"}</h1>'
                  f'<p>{e(exc.detail)}</p><p><a href="/">Return to the dataset catalogue</a></p></section>',
                  app_title=TITLE)
    result.status_code = exc.status_code
    return result


if __name__ == "__main__":
    if len(sys.argv) in (6, 7) and sys.argv[1] == "import":
        metadata = json.loads(Path(sys.argv[6]).read_text()) if len(sys.argv) == 7 else None
        print("Imported", import_csv(*sys.argv[2:6], metadata), "records")
    elif len(sys.argv) == 3 and sys.argv[1] == "seed-preview":
        seed_preview(sys.argv[2])
        print("Synthetic sample catalogue prepared")
    else:
        raise SystemExit("Usage: python app.py import FILE TITLE SOURCE URL [METADATA.json] | seed-preview ORIGIN")
