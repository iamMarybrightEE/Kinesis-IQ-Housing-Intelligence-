# Pod 1 – Dataset Scope and Validation Status

| | |
|---|---|
| Pod | Pod 1 – Tenant Vulnerability & Distress Intelligence |
| Projects | Project 1 (Tenant Vulnerability), Project 3 (Financial Distress & Eviction Forecasting) |
| Date | 2026-11-19 |
| Status | Scope agreed with the project lead (reply of 2026-11-19, below) |

## Decisions from the project lead (2026-11-19)

| Question | Lead's answer | What Pod 1 does |
|---|---|---|
| Census source | Neighbourhood Profiles at open.toronto.ca/dataset/neighbourhood-profiles | Already the source of the census pipeline (no change) |
| EPIC data | "EPIC data appears to be redacted, so using LTB L1 filings is the way to go" | EPIC is not ingested. LTB L1 orders are the agreed financial-distress measure (section 3) |
| Rent Bank data | L1 decision covers Rent Bank too (confirmed 2026-11-19) | Rent Bank is not ingested; the same L1 measure is used for Project 3 |
| "L1 filings" | Means the L1 orders in the public LTB catalogue (confirmed 2026-11-19) | `ltb_order_count` with `applications=["L1"]` counts L1 orders |
| Database | "Any SQL database is okay as long as the schema is adapted" | SQLite, with the KinesisIQ schema adapted column by column (`etl/schema.sql`) |
| Time period | "You can use the 2026 data for now" | LTB orders January–July 2026. Rows dated in other years are dropped and counted (`ORDER_YEARS` in `etl/pipelines/ltb_orders.py`), so a publisher back-fill cannot widen the scope without a decision |
| Spatial resolution | "We try to have neighbourhood/wards spatial resolution" | Every placed event carries both: ward in `site_id`, neighbourhood in `zone` |

## Decisions from the Pod 1 team review (2026-11-19)

| Question | Decision | Why |
|---|---|---|
| What "orders per 1,000 renters" counts | Two rates: `kind="eviction"` (L1, L2 or L4) for Project 1 and `kind="nonpayment"` (L1) for Project 3. Both count first decisions only (Order, ExParte Order) and leave out building-wide orders. All orders (`kind="all"`) is background only | The brief asks for eviction filings (Project 1) and the lead chose L1 (Project 3). All orders also counts 2,308 tenant and 157 co-op orders and 1,108 review or amended orders, which are second documents on a decided case. The ward ranking at the top is the same under every definition |
| `eviction` flag | L1, L2, L4; L3 left out (340 orders) | L3 rests on the tenant's own notice or agreement to leave: a consensual ending, not an eviction |
| `rentowed` flag | L1, L9; L10 left out (285 orders) | L10 claims money from a former tenant and is placed at the unit already left, so it is not current distress |

## 1. What each project needs

| Project | Data the brief names | What it is used for |
|---|---|---|
| 1 – Tenant Vulnerability | LTB eviction filings, Census socio-demographics, EPIC demographic metrics | Find which groups and places are most affected by evictions, and why |
| 3 – Financial Distress & Eviction Forecasting | Ward-level demand for emergency help (Toronto Rent Bank, EPIC) | Predict where eviction spikes will happen |

## 2. Datasets: decision and status

| Dataset | Publisher / link | Projects | Decision | Status |
|---|---|---|---|---|
| LTB Order Catalogue | Ontario Data Catalogue, `ltb-order-catalogue` – https://data.ontario.ca/dataset/ltb-order-catalogue | 1, 3 | **Core** – owned by Pod 1 | **Ingested and validated**: 17,143 Toronto events, Jan–Jul 2026. See `pod1_pipeline_report.md` (dataset 1) |
| Neighbourhood Profiles 2021 (158 model) | City of Toronto – https://open.toronto.ca/dataset/neighbourhood-profiles/ | 1 (and denominators for 3) | **Core** – owned by Pod 1 | **Ingested and validated**: 158 events. See `pod1_pipeline_report.md` (dataset 2) |
| EPIC (Eviction Prevention in the Community) metrics | City of Toronto – **not on the open data portal** | 1, 3 | **Not used** – lead: data appears to be redacted | Replaced by LTB L1 orders (lead's decision, 2026-11-19) |
| Toronto Rent Bank demand | City of Toronto / Neighbourhood Information Post – **not on the open data portal** | 3 | **Not used** – not provided | Replaced by LTB L1 orders: the L1 decision covers Rent Bank demand too (confirmed 2026-11-19) |
| City Wards (25-ward model), Neighbourhoods (158), Address Points | City of Toronto open data | all | Reference data for place matching (not events) | Downloaded and indexed by `python -m etl.run geo-setup` |

Searched on 2026-11-14: the Toronto open data catalogue has no EPIC or Rent Bank dataset. The closest result, "Wellbeing Youth – Housing Eviction Help", lists service locations, not demand.

### Datasets other pods own that Pod 1 may borrow later (not part of this deliverable)
Property Standards Service Requests (311) and RentSafeTO (Pod 4 / Pod 3), Daily Shelter Occupancy and the Centralized Waiting List (Pod 2), Demolitions, Building Permits and Short-Term Rentals (Pods 3 / 4). These would be used as model features in the next phase, taken from the owning pod's events instead of a second Pod 1 pipeline.

## 3. Financial-distress measure: LTB L1 orders (agreed with the lead)

As agreed with the project lead on 2026-11-19, Pod 1 uses **LTB orders that include an L1 application (eviction for non-payment of rent), per ward and neighbourhood per month**, in place of EPIC / Rent Bank demand. Registered as `ltb_order_count` with `applications=["L1"]`, and as a rate per 1,000 renter households with `orders_per_1000_renters(kind="nonpayment")` (first decisions only; Toronto 15.8, Ward 7 46.9). A wider variant, `payload.rentowed` (L1 or L9: 9,454 orders), adds rent owed by current tenants without an eviction request. L4 orders (breach of a settlement, 2,051) are left out of both, because whether they concern payment is only in the PDF.

| | Rent Bank / EPIC demand (in the brief) | LTB L1 orders (used) |
|---|---|---|
| What it measures | Households asking for help **before** losing their home | Cases that reached an LTB **order** on unpaid rent |
| Timing | Leading: comes before eviction | Later: the dispute has already reached the tribunal |
| Coverage | Only households that know about and apply to the programs | Only disputes that reached an order; settled cases are missing |
| Availability | Not public | Public, 9,300 Toronto orders Jan–Jul 2026 |

"L1 filings" in the lead's reply refers to these L1 orders (confirmed 2026-11-19). Because the catalogue lists orders (decisions), applications that settled or were withdrawn before an order are not counted.

**What this changes:** with L1 orders, Project 3 can describe *where* non-payment evictions are concentrated and how they move month to month. It **cannot** claim an *early* warning in the sense the brief intends, because L1 orders come after the distress the Rent Bank sees. Any forecast built on L1 orders must say so.

**If EPIC or Rent Bank data becomes available later:** add `etl/pipelines/epic.py` / `rent_bank.py` using the same `make_event` and `fill_geo_json` steps, and add each to the Pod 1 pipeline report as a new dataset. Information to request: geography (ward, neighbourhood or postal prefix), period (monthly preferred), years covered, counts of applications and approvals, amounts if available, and how small counts are suppressed.

## 4. How the datasets were validated

| Check | LTB Orders | Neighbourhood Profiles |
|---|---|---|
| Source and resource recorded | yes (`.meta.json` saved with each download) | yes |
| Rows read → kept → loaded | 57,328 → 17,143 Toronto → 17,143 | 158 → 158 → 158 |
| Placed in a ward | 97.5% (424 unresolved, labelled) | 100% |
| Place cross-checks | ward vs boundary 100%; former-municipality agreement 97.7% | neighbourhood codes match the boundary file (158/158) |
| Time format (ISO UTC) | 0 errors | 0 errors |
| Coordinates stored as a pair | 0 violations | n/a (null) |
| Full postal codes stored | 0 | 0 |
| Unit numbers in stored street | 0 | n/a |
| Hidden / suppressed values | n/a | 0 in the 14 chosen fields |
| No personal names stored | 0 of 17,143 events contain any of the 132,213 source name parts (word-level scan; 668 public place names that equal a name are reported separately; every other text value fits its fixed vocabulary; every stored street is a City street) | n/a |
| Re-run creates no duplicates | second run: 0 inserted | 0 inserted |
| Spot-check vs OpenStreetMap | 20 random orders: 19/20 confirmed, 1 on a ward boundary (City record supports our ward); no wrong building | n/a |

Reproduce: `python -m etl.run all` then `python -m etl.run validate`.
