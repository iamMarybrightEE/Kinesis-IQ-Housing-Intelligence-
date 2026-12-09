# KinesisIQ Housing Intelligence – Pod 1

**Tenant Vulnerability & Distress Intelligence**

- Project 1: tenant vulnerability (who is evicted, why, where)
- Project 3: financial distress and eviction forecasting (where evictions will spike)

This repo ingests open datasets into the standard KinesisIQ **events table** (SQLite), resolves every row to a Toronto ward and neighbourhood offline, and exposes registered **measures** over those events.

## Submission

| File | What it is |
|---|---|
| `reports/pod1_etl_mapping_report.docx` | ETL Pipeline & Mapping Report: all seven datasets, cleaning, event mapping, validation |
| `reports/pod1_measures_indicators_report.docx` | Measures & Indicators Report: registered measures, indicators, baselines |
| `reports/pod1_final_narrative_report.docx` | Final Narrative & Dashboard Report: findings, early-warning signals, limits |
| `reports/pod1_slides.pptx` | Presentation (speaker notes included) |
| `dashboard/` + `api/` | Interactive dashboard (`python -m api`, then http://127.0.0.1:8000) |

| Folder | Contents |
|---|---|
| `etl/` | Pipelines that map each source to the events schema |
| `measures/` | Registered measures and indicators |
| `analysis/` | Analyses behind the reports and dashboard; results in `reports/results/` |
| `reports/` | Deliverables above; `results/` holds the analysis results the dashboard reads |
| `tests/` | Offline tests (`pytest`) |
| `notebooks/` | Google Colab notebook that runs the whole project |

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

python -m etl.run init-db                  # create data/kinesis_events.sqlite
python -m etl.run geo-setup                # one-time: wards, neighbourhoods, address index, neighbourhood->ward weights (~5 min)
python -m etl.run all                      # run every pipeline
python -m etl.run validate                 # every pipeline (PDF details included): counts, place checks, PII scan, address spot-check sheet
python -m etl.run sample                   # one source row + its event (report section 4)
python -m measures.run --list              # registered measures
python -m measures.run ltb_order_count --zone 022   # one neighbourhood
python -m measures.run ltb_order_count --site ward_07 --param flag='"eviction"' --param first_decisions_only=true
pytest                                     # offline tests

# Phase 2: order PDFs, context data, indicators, analysis, dashboard
python -m etl.run ltb_order_details --sample   # NLP on order PDFs: 191 building-wide + 1,000 stratified (weighted)
python -m etl.run ltb_order_details            # every 2026 order (hours; saves every 500; PDFs cached in data/nlp/pdf)
python -m etl.run nlp-review                   # sheet for checking the PDF extraction by hand
python -m etl.run rentsafeto_evaluations       # Big Picture context (also: sr311_tenant, shelter_occupancy, rental_demolition)
python -m analysis.run                         # who, types, forecast, hotspots (DBSCAN), big_picture, nlp_quality, signals -> reports/results/*.json
python -m api                                  # API + built dashboard on http://127.0.0.1:8000
#   (responses are cached in memory and the default view is pre-loaded at start: restart after an ETL or analysis run)
cd dashboard && npm install && npm run build   # build the dashboard once (npm run dev for development on :5173)
```

Each run writes its stats to `reports/run_logs/` (git-ignored). Copy the numbers into the pipeline report.

Downloads are cached in `data/raw/`. A run downloads a file again only when the portal reports a newer version than the cached one; if the portal cannot be reached, the cached files are used with a warning, so runs work offline. `--refresh` forces a new download. Changing the street rules in `etl/geo.py` (`INDEX_VERSION`) requires `python -m etl.run geo-setup` again; it rebuilds the address index from the cached download.

**Google Colab:** `notebooks/pod1_colab.ipynb` runs the whole project (set-up, ETL, measures, optional PDF sample and analysis) with nothing installed locally.

## Pipelines

| Command | Source | Grain | Events (Nov 2026) |
|---|---|---|---|
| `python -m etl.run ltb_orders` | Ontario Data Catalogue, [LTB Order Catalogue](https://data.ontario.ca/dataset/ltb-order-catalogue) | one event per order document, Toronto only | 17,143 |
| `python -m etl.run neighbourhood_profiles` | Toronto Open Data, [Neighbourhood Profiles](https://open.toronto.ca/dataset/neighbourhood-profiles/) 2021, 158 model | one event per neighbourhood | 158 |

EPIC and Toronto Rent Bank demand are not used: neither is on the open data portals, and the project lead (2026-11-19) noted EPIC data appears to be redacted and directed Pod 1 to use LTB L1 orders instead (`ltb_order_count` with `applications=["L1"]`).

Rates per 1,000 renter households (`measures.library.orders_per_1000_renters`) come in two kinds, decided by the team on 2026-11-19: `kind="eviction"` (L1, L2 or L4 orders, Project 1) and `kind="nonpayment"` (L1 orders, Project 3). Both count first decisions only (Order, ExParte Order) and leave out building-wide orders; `kind="all"` is background only. Each rate also returns a 95% range, a `low_confidence` flag (fewer than 50 orders or 1,000 renter households) and the period it covers. The `eviction` flag leaves out L3 (the tenant's own notice) and `rentowed` leaves out L10 (a former tenant's debt).

### Phase 2 pipelines

| Command | Source | Owner | Grain |
|---|---|---|---|
| `ltb_order_details` | Order PDFs linked from the LTB catalogue | Pod 1 | one detail event per order: outcome, hearing, tenant present, arrears, rent, grounds, units affected (building-wide orders), above-guideline % |
| `rentsafeto_evaluations` | RentSafeTO Apartment Building Evaluations | Pods 3/4 | one event per building evaluation |
| `sr311_tenant` | 311 Service Requests 2026 (tenant-relevant types) | Pod 4 | one event per request |
| `shelter_occupancy` | Daily Shelter & Overnight Occupancy | Pod 2 | one event per date x sector x beds/rooms |
| `rental_demolition` | Rental Demolition and Replacement | Pods 3/4 | one event per RH file |

The four context readers are thin Pod 1 readers of datasets other pods own (`payload.ownerpod`), used until those pods share their events tables. `all` runs every pipeline except `ltb_order_details`.

Indicators (`measures/indicators.py`) are built only from registered measures: `eviction_rate`, `nonpayment_rate`, `order_rate`, `acceleration` (window vs a chosen historical baseline), `concentration_shift` (is activity moving into a place?), `vulnerability_index` (census). The dashboard (`dashboard/`, React) only displays what the API (`api/app.py`) returns.

## Repository layout

```
etl/
  schema.sql        events table (SQLite translation of the KinesisIQ Postgres schema)
  config.py         paths, timezone, UUID namespace, consent defaults
  ckan.py           CKAN client for open.toronto.ca and data.ontario.ca (cached downloads)
  events.py         make_event(): UUID5 ids, UTC times, schema validation
  db.py             init + idempotent upsert
  geo.py            offline resolver + fill_geo_json() (no live geocoding)
  validate.py       per-source checks and the LTB PII scan
  samples.py        source row -> event examples for reports
  run.py            CLI entry point
  pipelines/        one module per dataset: extract() / transform() / run()
analysis/           who (Project 1), types (neighbourhood typology), forecast (Project 3),
                    big_picture (other pods' events), nlp_quality -> reports/results/
api/                FastAPI layer the dashboard calls (no formulas in the UI)
dashboard/          React + Vite story dashboard (consumption layer only)
measures/
  indicators.py     behavioural indicators composed from registered measures
  series.py         week / month / quarter / year windows in Toronto time
  registry.py       register() + calculate(): calculator(inputs, context, params) -> value, confidence, diagnostics
  library.py        Pod 1 measures
  run.py            CLI for measures
reports/            pod1_etl_mapping_report, pod1_measures_indicators_report, pod1_final_narrative_report (.docx),
                    pod1_slides.pptx; results/ (analysis results read by the API)
notebooks/          pod1_colab.ipynb: the whole project in Google Colab
tests/              offline tests
data/               (git-ignored) raw downloads, reference files, SQLite DB
```

## Conventions everyone must follow

| Rule | Detail |
|---|---|
| `event_id` | `uuid5(EVENT_NAMESPACE, "<source>:<stable source key>")`, built only through `make_event`. Re-running a pipeline never duplicates rows. |
| `event_time` | ISO-8601 UTC ending in `Z`. Dates mean local Toronto midnight: `toronto_to_utc("2026-03-01")` gives `2026-03-01T05:00:00Z`. |
| `site_id` | `ward_01` … `ward_25` (2018 25-ward model). `toronto_unresolved` when a Toronto row cannot be placed. |
| Neighbourhood code | 3-digit, zero-padded 158-model code (`"001"`), stored in `zone` and in `geo_json.neighbourhood_code`, for every source. |
| Ward totals of neighbourhood data | Never assign a neighbourhood to one ward. Split it by its share of City address points (`neighbourhood_ward_weights()`; `census_value` already does this). |
| `payload` keys | one lowercase word (`nonpayment`, not `non_payment`), so measures can read `payload.<field>`. |
| Coordinates | stored as a pair or not at all. |
| Consent (open data) | `public_data`, `["analytics","research"]`, `public`. |
| Privacy | No personal names, ever. LTB name columns are never stored (only `validate`'s PII scan reads them, to prove none were stored). Unit numbers are stripped. Order PDFs are masked by `etl/redact.py` (spaCy NER + party-block and unit rules; `python -m spacy download en_core_web_sm`) before any rule reads them; `python -m analysis.redaction_check` proves nothing is left. Scanned orders are read by `etl/ocr.py` once Tesseract is installed. Full postal codes are reduced to the 3-character prefix. Only City street names are stored. `validate` must report 0 names, 0 full postal codes, 0 unexpected text values and 0 non-City streets before a commit. |
| Geography | Resolve once per batch with `fill_geo_json`. No per-row geocoder calls. |
| Measures | Register once in `measures/library.py`. Dashboards and notebooks call `calculate()`; they never re-implement a formula. |

## Adding a pipeline

1. Create `etl/pipelines/<name>.py` with `SOURCE`, `extract(refresh)`, `transform(rows, resolver)` returning `(events, stats)`, and `run(con, refresh, limit)`.
2. Register it in `etl/pipelines/__init__.py`.
3. Add offline tests in `tests/`.
4. Run it, then `validate` and `sample`, and add it to the Pod 1 pipeline report as a new dataset (its own cleaning, mapping and sample sections).

## Database

The KinesisIQ production schema is Postgres. The project lead confirmed (2026-11-19) that any SQL database is fine as long as the schema is adapted, so this repo uses SQLite with the same columns and meaning: UUID, TIMESTAMPTZ and JSONB are stored as TEXT, and `consent_scope` as a JSON array. The GIN index and `COMMENT ON` statements have no SQLite equivalent; the column descriptions are in `etl/schema.sql` and here.
