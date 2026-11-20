# KinesisIQ Housing Intelligence – Pod 1

**Tenant Vulnerability & Distress Intelligence**

- Project 1: tenant vulnerability (who is evicted, why, where)
- Project 3: financial distress and eviction forecasting (where evictions will spike)

This repo ingests open datasets into the standard KinesisIQ **events table** (SQLite), resolves every row to a Toronto ward and neighbourhood offline, and exposes registered **measures** over those events.

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

python -m etl.run init-db                  # create data/kinesis_events.sqlite
python -m etl.run geo-setup                # one-time: wards, neighbourhoods, address index, neighbourhood->ward weights (~5 min)
python -m etl.run all                      # run every pipeline
python -m etl.run validate                 # counts, place checks, PII scan, writes data/spotcheck/ltb_address_spotcheck.csv
python -m etl.run sample                   # one source row + its event (report section 4)
python -m measures.run --list              # registered measures
python -m measures.run ltb_order_count --zone 022   # one neighbourhood
python -m measures.run ltb_order_count --site ward_07 --param flag='"eviction"' --param first_decisions_only=true
pytest                                     # offline tests
```

Each run writes its stats to `reports/run_logs/` (git-ignored). Copy the numbers into the pipeline report.

Downloads are cached in `data/raw/`. A run downloads a file again only when the portal reports a newer version than the cached one; if the portal cannot be reached, the cached files are used with a warning, so runs work offline. `--refresh` forces a new download. Changing the street rules in `etl/geo.py` (`INDEX_VERSION`) requires `python -m etl.run geo-setup` again; it rebuilds the address index from the cached download.

## Pipelines

| Command | Source | Grain | Events (Nov 2026) |
|---|---|---|---|
| `python -m etl.run ltb_orders` | Ontario Data Catalogue, [LTB Order Catalogue](https://data.ontario.ca/dataset/ltb-order-catalogue) | one event per order document, Toronto only | 17,143 |
| `python -m etl.run neighbourhood_profiles` | Toronto Open Data, [Neighbourhood Profiles](https://open.toronto.ca/dataset/neighbourhood-profiles/) 2021, 158 model | one event per neighbourhood | 158 |

EPIC and Toronto Rent Bank demand are not used: neither is on the open data portals, and the project lead (2026-11-19) noted EPIC data appears to be redacted and directed Pod 1 to use LTB L1 orders instead (`ltb_order_count` with `applications=["L1"]`). See `reports/pod1_dataset_scope.md`.

Rates per 1,000 renter households (`measures.library.orders_per_1000_renters`) come in two kinds, decided by the team on 2026-11-19: `kind="eviction"` (L1, L2 or L4 orders, Project 1) and `kind="nonpayment"` (L1 orders, Project 3). Both count first decisions only (Order, ExParte Order) and leave out building-wide orders; `kind="all"` is background only. Each rate also returns a 95% range, a `low_confidence` flag (fewer than 50 orders or 1,000 renter households) and the period it covers. The `eviction` flag leaves out L3 (the tenant's own notice) and `rentowed` leaves out L10 (a former tenant's debt).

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
measures/
  registry.py       register() + calculate(): calculator(inputs, context, params) -> value, confidence, diagnostics
  library.py        Pod 1 measures
  run.py            CLI for measures
reports/            pod1_pipeline_report: the Pod 1 report on the template (both datasets);
                    ltb_orders_report, neighbourhood_profiles_report: the same content per dataset;
                    pod1_dataset_scope: dataset choices and decisions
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
| Privacy | No personal names, ever. LTB name columns are never stored (only `validate`'s PII scan reads them, to prove none were stored). Unit numbers are stripped. Full postal codes are reduced to the 3-character prefix. Only City street names are stored. `validate` must report 0 names, 0 full postal codes, 0 unexpected text values and 0 non-City streets before a commit. |
| Geography | Resolve once per batch with `fill_geo_json`. No per-row geocoder calls. |
| Measures | Register once in `measures/library.py`. Dashboards and notebooks call `calculate()`; they never re-implement a formula. |

## Adding a pipeline

1. Create `etl/pipelines/<name>.py` with `SOURCE`, `extract(refresh)`, `transform(rows, resolver)` returning `(events, stats)`, and `run(con, refresh, limit)`.
2. Register it in `etl/pipelines/__init__.py`.
3. Add offline tests in `tests/`.
4. Run it, then `validate` and `sample`, and add it to the Pod 1 pipeline report as a new dataset (its own cleaning, mapping and sample sections).

## Database

The KinesisIQ production schema is Postgres. The project lead confirmed (2026-11-19) that any SQL database is fine as long as the schema is adapted, so this repo uses SQLite with the same columns and meaning: UUID, TIMESTAMPTZ and JSONB are stored as TEXT, and `consent_scope` as a JSON array. The GIN index and `COMMENT ON` statements have no SQLite equivalent; the column descriptions are in `etl/schema.sql` and here.
