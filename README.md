# Public Data Explorer

Import attributed CSV datasets and explore them with searchable, paginated HTML tables.

**Status:** work-in-progress first vertical slice; not ready for live production traffic. Independent open-source project; **not affiliated with or endorsed by the Government of Ghana, GGDS maintainers, or any ministry**. No government coat of arms or official institutional masthead is bundled.

## Design-system policy

Use official GGDS packages rather than a competing component library. Version initially pinned to `@ggds/css@0.5.0`. The project must distinguish its own application bugs from upstream GGDS issues. Do not use or redistribute Nana's private code.

## Performance policy

- Cold first-use lightweight routes target **≤100 KiB** transferred; interactive routes **≤150 KiB**; compressed initial JavaScript **≤40 KiB**. Measure real network loads in PRs.
- Initial routes are HTML-first with no required client JS, and heavy future features must load on demand.
- Real 3G trace, low-end phone testing, accessibility testing, security review and functional verification are release requirements.
- See `docs/performance.md` and `.github/workflows/ci.yml`.

## Roadmap / scope

Current slice does not claim full product maturity. The next tasks include authentication/permissions where appropriate, rate limiting, retention/privacy policy, reliable hosting, testing on real low-end Android phones, and monitoring.

## Run locally

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
# Required to load the genuine GGDS CSS (internet/npm access required):
npm install --ignore-scripts --no-audit --no-fund
npm run ggds:assets
uvicorn app:app --reload --port 8000
```

Open http://127.0.0.1:8000 . For local checks:

```bash
pytest -q
PYTHONPATH=. python tools/perf_budget.py
```

`ggds.min.css` is generated from the official npm package and intentionally not checked in. Without it the HTML still works, but the design system has **not** been visually verified. Real cold-cache network measurements are pending.

Never deploy the current slice as a public live service without authenticating administrators, implementing abuse/rate-limit protection, privacy controls, secure hosting, independent security review, accessibility checks and real device testing.

## Current capability

The read-only public application exposes an accessible source-attributed data table; import a locally reviewed CSV file with:

```bash
python app.py import example-data/sample.csv 'Illustrative counts' 'Community Labs synthetic data' 'https://example.org/'
```

Search and pagination use SQL queries rather than downloading the full dataset. Inputs are escaped and CSV imports are capped; trusted source review and import-transaction hardening are required before production.

### Official GGDS subsetting

The asset build runs the actual upstream `ggds-css-subset` tool on `app.py` and `core.py`, generating only the GGDS CSS components used. No custom component library is shipped. `static/ggds.min.css` is a generated, ignored file.

### Downloading a filtered dataset

The dataset page includes **Download matching records as CSV**, served by a streaming endpoint so that the entire table does not need to be downloaded when opening the page. CSV exports are encoded UTF-8 (with BOM), protect spreadsheet cells beginning with formula-like prefixes, and treat `%` and `_` as literal text in search. CSV export is not an assertion that the imported data is accurate or licensed for redistribution; dataset publishers must verify sources and licences before deployment.

## Data catalogue and explorer

- The catalogue supports keyword and topic filters. Each dataset provides a searchable,
  paginated table and can also be filtered by exact field value. The CSV export uses
  the same filters across all matches, not just the displayed page.
- **Chart record counts** opens a separate, server-rendered grouping view. It shows
  the 12 most frequent groups with a matching accessible table. It counts records,
  not numeric values inside the dataset, and does not download records into a client chart engine.
- Source attribution, licence, cadence, coverage and field descriptions are displayed
  when supplied. A source link is not an endorsement or independent verification.
  Only ingest data you have permission to redistribute.

Build the official CSS subset before opening the UI. For local synthetic testing only:

```sh
npm install --ignore-scripts
npm run ggds:assets
python app.py seed-preview http://127.0.0.1:8000
uvicorn app:app --host 127.0.0.1 --port 8000
```

For a locally started explorer, the fixture link points to `/fixtures/`. In the
private Community Labs hub, that page is hosted once at the shared origin.

Optionally pass a metadata JSON file after the publication URL when importing:

```sh
python app.py import records.csv "Title" "Publisher" https://example.test/source metadata.json
```

Fields: `category` (Civic infrastructure, Education, Environment or Other),
`description`, `licence`, `cadence`, `period`, `updated`, `dictionary` (object keyed by
CSV header), and `synthetic` (boolean). Existing imports remain compatible. Import
caps: 10 MB, 20,000 records, 20 fields. File imports are local maintainer actions;
there is no public file-upload endpoint or authenticated publisher UI.

Automated coverage includes filtered views and export, chart count consistency,
synthetic provenance, keyboard skip link, and Chromium reflow/axe at 320, 360,
375, 390, 430 and 1280 CSS pixels. Simulated-network and automated checks do not
establish WCAG compliance, Android-device performance or Mobile Safari behaviour.
