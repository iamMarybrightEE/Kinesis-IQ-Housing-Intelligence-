# Pod 1 – Dataset Pipeline Report

| | |
|---|---|
| Team | Pod 1 – Tenant Vulnerability & Distress Intelligence |
| Members | Etim Marybright Ekpenyong (Integration Lead), Maivi Jackson Kalisto (Data Engineer), Iwodi Simon (Data Engineer), Johnson Cindy (Spatial Lead), Julius Kategaya (Data Analyst), Abraham Bol Maluk (Validation & QA) |
| Pipeline commands | `python -m etl.run ltb_orders` and `python -m etl.run neighbourhood_profiles` (`python -m etl.run all` runs both) |
| Dataset name or names | 1. LTB Order Catalogue; 2. Neighbourhood Profiles (2021 Census, 158-neighbourhood model) |
| Publisher and link | 1. Tribunals Ontario / Ontario Data Catalogue – https://data.ontario.ca/dataset/ltb-order-catalogue (CKAN id `ltb-order-catalogue`); 2. City of Toronto, Social Development – https://open.toronto.ca/dataset/neighbourhood-profiles/ |
| Date | 2026-11-20 |
| Report status | Draft |

> Note: the project brief links `data.ontario.ca/dataset/landlord-and-tenant-board-ltb-orders`. That id no longer exists; the dataset is now `ltb-order-catalogue`.

Pod 1 owns one pipeline that loads two datasets: LTB orders (the events being counted) and the 2021 census neighbourhood profiles (the renter households and vulnerability fields they are compared against). Following the template, each dataset has its own cleaning table, mapping table and sample; the measures and conclusion cover both.

## 1. Introduction

### The sources
#### Dataset 1: LTB Order Catalogue
The Landlord and Tenant Board (LTB) publishes a monthly catalogue of its final orders on the Ontario Data Catalogue (CKAN). We load the CSV resource "LTB Orders: Jan 2026 – Dec 2026" (resource id `86e75d11-1c2c-4cd9-9b0d-9fccec302b30`, about 22 MB) through our CKAN client. Each row indexes one order document and links to its PDF. The current file covers orders issued **January to July 2026** across Ontario (plus one order dated 2025, outside Toronto). The publisher states that newer orders appear 2–3 months after issue and that orders back to 2021 "will be published in phases". Orders under a confidentiality order are excluded by the publisher.

#### Dataset 2: Neighbourhood Profiles 2021
The City of Toronto publishes Statistics Canada census data re-tabulated to its 158 social-planning neighbourhoods. We load the XLSX resource `neighbourhood-profiles-2021-158-model` (CKAN resource `19d4a806-7385-4889-acf2-256f1e079060`, file `nbhd_2021_census_profile_full_158model.xlsx`) through the City CKAN client. It is not in the CKAN datastore, so the file is downloaded. It is refreshed "as available", i.e. once per census. The rows describe the population on **Census day, 11 May 2021**, and income questions refer to **2020**. Earlier profiles (2001–2016) use the old 140-neighbourhood model and are not loaded.

### What it is about
#### Dataset 1: LTB Order Catalogue
One row is **one order document issued by the LTB**, such as an order, an ex parte order, a review order or an amended order. It is not a filing: one case (File Number) can produce several documents. Important columns:

- **Applications**: the application types decided, e.g. `L1` (landlord: non-payment of rent), `L2` (landlord: other grounds to end a tenancy), `L4` (landlord: breach of a settlement), `T2` (tenant: tenant rights), `T6` (tenant: maintenance). An order can cover several, separated by `;`.
- **Application Type**: `L` landlord, `T` tenant, `C` co-op.
- **Rental Unit Address**: unit, street address, city and postal code.
- **Order Date**, **Document Type**, **Document ID**, and a PDF link.
- **Name columns** (tenant, landlord, agent, occupant, co-op member): personal information, never stored.

Of 57,328 Ontario rows, **17,143 are Toronto orders** (postal code starting with `M`, or a Toronto city name when there is no postal code), from **15,569 distinct case files**.

#### Dataset 2: Neighbourhood Profiles 2021
The workbook is wide: each of its 2,603 rows is a census characteristic and each of the 158 columns is a neighbourhood. After loading, **one event is one neighbourhood's profile**. We keep 14 characteristics relevant to tenant vulnerability: population, seniors, households, owners, renters, median household income, low-income prevalence (LIM-AT), lone-parent households, the share of tenant households in subsidized housing, spending 30% or more on shelter, and in core housing need, recent immigrants (2016–2021), visible minority population, and the unemployment rate. The neighbourhood's TSNS 2020 designation (Neighbourhood Improvement Area, Emerging, or neither; two Improvement Area labels add a "formerly" note) is also kept. Statistics Canada hides some cells with markers such as `...`, `..`, `x` or `F`; the pipeline treats any non-numeric value as hidden. None of the 14 chosen characteristics were hidden for any neighbourhood in this release.

### How it can be used
#### Dataset 1: LTB Order Catalogue
- Where landlord eviction orders (L1, L2, L4) concentrate, by ward and neighbourhood, and how that changes month to month.
- The share of orders driven by non-payment of rent (L1), a direct financial-distress signal for Project 3.
- Combined with census events: orders per 1,000 renter households, and how that relates to low income, rent burden and other vulnerability measures (Project 1).

It **cannot** answer yet:
- Eviction **reasons beyond the application type**, rent owed (arrears) or rent amounts. These are only in the PDFs (next phase: OCR + NER redaction).
- **Filing volumes or trends before 2026.** The catalogue holds orders, not filings, and only seven months are published so far.
- Outcomes (whether a tenant was actually evicted).

#### Dataset 2: Neighbourhood Profiles 2021
- Rank and cluster neighbourhoods and wards by vulnerability (low income, rent burden, core housing need, recent immigrants), which is the base for Project 1's clustering.
- Denominators for other events, e.g. LTB orders per 1,000 renter households.

It **cannot** answer: change over time (one snapshot); anything below neighbourhood level; or exact ward totals, because neighbourhoods do not nest inside wards.

Together, the two datasets give the rates in section 5: LTB orders per 1,000 renter households, by ward and neighbourhood.

## 2. Data cleaning

### Dataset 1: LTB Order Catalogue
| Situation in the source | What we stored | Why |
|---|---|---|
| Tenant, landlord, agent, occupant and co-op names in 8 columns | Nothing. The reader selects allowed columns by position; name columns are never copied out of the parsed row or stored (only the validate PII scan reads them, to prove none were stored) | Personal information. The brief requires strict PII removal. An automated word-level scan compared every run of words in every stored text value (text_input, payload, geo_json) with the 132,213 name parts in the source: 0 of 17,143 events contain a name. In 668 events a City street or neighbourhood name happens to equal a name in the file (e.g. a street named after a person); these are place names, not leaks. Only streets that exist in the City address list are stored, and every other text value must fit its field's fixed vocabulary (application codes, document types, document IDs), which also catches a short name or a lone surname: 0 exceptions. |
| Unit number inside the address, e.g. `[unit]-70 STEVENVALE DR` (15,705 Toronto rows) | Street name only (`STEVENVALE DR`) plus building coordinates; unit dropped | Exact unit numbers are PII under the brief. Building level is enough for ward/neighbourhood analysis. For the 1,175 placed orders that have no unit number and are not building-wide (many of them houses), the stored building coordinate can be the home's own address, which the LTB already publishes in the catalogue. It is kept because the hotspot clustering the brief plans (DBSCAN) needs point locations, the brief asks only that coordinates be stored as a pair, and its PII rule (tenant names, representative names, exact unit numbers) is met: names are never stored and unit numbers are removed. Units written after the street (e.g. "UNIT 12", "APT 3", "#4") are removed too, and validate confirms no stored street contains a digit. |
| Full postal code, e.g. `M1G ***` | First three characters only (`M1G`) in `geo_json.postal_prefix` | A full postal code can narrow to a few buildings. The prefix is the KinesisIQ resolver key. A few malformed source addresses repeat the full postal code inside the street text; it is removed there too, and validate confirms 0 events store a full postal code. The check covers every stored column except the hash ids (event_id, anon_id, privacy_token), and any spelling of a postal code (with a space or a hyphen, lower case, or run into other text). |
| PDF link (`=HYPERLINK(...)` formula) | Not stored; `payload.documentid` kept | `documentid` is enough to find the PDF in the next phase without storing a spreadsheet formula. |
| Rows dated outside 2026 | Dropped and counted (dropped_outside_order_years) | The project lead's decision (2026-11-19) is to use 2026 data for now. If the publisher back-fills earlier years into the file, those rows are dropped and counted instead of silently widening the scope. No Toronto row in the current file is dated outside 2026. |
| Rows outside Toronto (40,185) | Dropped | Pod 1 covers the City of Toronto. Toronto is identified by postal codes starting with `M`, falling back to city names (Toronto, North York, Scarborough, Etobicoke, York, East York) when there is no postal code. |
| Building-wide orders: the unit column says "Multiple Rental Units" (838 rows Ontario-wide; 191 in Toronto, 181 of them L5 rent increases above the guideline) | Building address taken from Complex Address; flagged `payload.multiunit = true` | The building is named in Complex Address, so these orders can be placed (175 of the 191 were). One order covers a whole building, so measures about unit-level disputes should exclude multiunit orders. |
| Three address columns with different formats | Used `Rental Unit Address/`, then the `//` variant, then `Complex Address`, taking the first that names a city or postal code | The first column is the most complete (3 blanks out of 57,328). |
| Address not found in the City address list (387) or matching two wards (37) | `site_id = toronto_unresolved`, postal prefix kept, coordinates null | Better to report an unplaced row than to guess a ward. 97.5% of Toronto orders were placed. Cross-checks: the ward from the address list matches the ward boundary at the stored coordinates for all 16,719 placed orders (100%); where the address names a former municipality (8,926 orders), a City address with that number and street exists in that former municipality 97.7% of the time. The 208 disagreements (2.3%) have not been investigated: some may be former-city names used loosely, others wrong matches. Spellings are aligned with the City's address file: street types (Circle → CRCL, Circuit → CRCT, PKY → PKWY, Gate → GT, Pathway → PTWY), Saint → ST, Lakeshore Blvd → Lake Shore Blvd, apostrophes (Queen's, D'Arcy, O'Connor) and street text typed twice. With these rules and the building-address fix, placed orders rose from 16,234 of 16,952 in the first run (95.8%) to 16,719 of 17,143 (97.5%); the 191 orders added in between are the building-wide orders read from Complex Address. |
| Order Date has no time | Local midnight in America/Toronto, converted to UTC | Template rule for date-only values. |
| Possible duplicate Document IDs | First kept, rest dropped and counted (0 found in this file) | Document ID is the event key; keeps re-runs stable. |
| `Applications` as text `L1;L2` | List `["L1","L2"]` plus flags `nonpayment` (L1), `rentowed` (L1 or L9) and `eviction` (L1, L2 or L4) | Measures need to filter by type without parsing strings. |

### Dataset 2: Neighbourhood Profiles 2021
| Situation in the source | What we stored | Why |
|---|---|---|
| Wide layout (characteristics × neighbourhoods) | One event per neighbourhood, characteristics in `payload` | The events table is one row per fact-bearing unit. |
| Row labels repeat (e.g. "65 years and over" appears 4+ times; "% in core housing need" twice) | Each field is found by an anchor row plus the label that follows it, e.g. "Renter" after "Total - Private households by tenure" | Picking by label alone would take the wrong row. Picking by row number breaks if the City edits the file. |
| Suppressed values (`...`, `..`, `x`, `F` or other non-numeric text) | Field `null` and its name added to `payload.suppressed` | A hidden value is not zero. 0 occurrences for the chosen fields in this release. |
| Neighbourhood numbers `1`…`174` in the workbook, `001`…`174` in the boundary file | 3-digit zero-padded code everywhere (`001`) | One canonical join key. The first run without this left 89 neighbourhoods without a ward. |
| Neighbourhoods are not inside wards: 37 of 158 have under 90% of their City address points in one ward | site_id = ward containing the neighbourhood's interior point. Ward-level measures instead split each neighbourhood across wards by the share of its City address points in each ward (data/reference/nbhd_ward_weights.json, built by geo-setup) | site_id needs one ward per event, but counting a split neighbourhood in one ward distorts ward totals: Ward 7's LTB orders (all kinds) per 1,000 renters would read 84.9 instead of 68.9. Address points are a proxy for where residents live. |
| All 14 fields come from tables Statistics Canada labels "25% sample data" (long-form census), including population and tenure | Stored as published | Values are estimates with random rounding, so they can differ slightly from the 100% census counts published elsewhere. All fields share the same basis, so ratios between them are consistent. |
| Census day has no time | 2021-05-11 local midnight → `2021-05-11T04:00:00Z` | Template rule for date-only values. |
| Medians cannot be added | `census_value` returns null for `medianincome` at ward level, with a reason | Avoids a mathematically wrong ward median. |

## 3. Mapping to the events table

ingested_at is set by the database at load time and is not mapped. The two datasets map differently, so the mapping section is given once per dataset, as the template asks.

### Dataset 1: LTB Order Catalogue
| events column | Required | What this column is for | Source field or rule | Why |
|---|---|---|---|---|
| event_id | Yes | Stable id for this row | `uuid5(namespace, "ltb_orders:" + Document ID)` | Document ID is unique per document; a re-run produces the same id (verified: second run inserted 0 rows). |
| source | Yes | Pipeline name | `ltb_orders` | Same string on events and measure definitions. |
| anon_id | Yes | Case grouping key | first 16 hex characters of SHA-256 of `LTB_FILE|` + File Number | Groups the documents of one case. File Numbers are public and follow a short pattern, so the hash can be reversed by trying numbers: it is a grouping key, not anonymisation. It identifies no person. |
| site_id | Yes | Place | ward from the address lookup (`ward_01`…`ward_25`); `toronto_unresolved` if not placed | Wards are the pod's common unit for joins and forecasting. |
| zone | No | Finer place | neighbourhood code (3-digit) of the neighbourhood that contains the matched address point, e.g. `141`; null when not placed | Same convention as the census events, so any measure can filter by neighbourhood through zone. |
| event_time | Yes | When the fact happened (UTC) | Order Date, local midnight → UTC | The order date is the only date published. It is not the filing date. |
| modality | Yes | Kind of row | `ltb_order` | One modality for this table. |
| text_input | No | Label the table adds | Applications, e.g. `L1;L2` | The application type is the order's category. |
| payload | No | Facts for measures | see below | |
| consent_method | Yes | How consent was obtained | `public_data` | Open government data. |
| consent_scope | Yes | What the row may be used for | `["analytics","research"]` | Template value for City open data. |
| privacy_token | Yes | Privacy marker | `public` | Template value for City open data. |
| geo_json | No | Resolver result | `fill_geo_json` on the parsed address, against City Address Points, City Wards and Neighbourhoods (offline) | Coordinates are stored only when an address point matched. |

#### Payload fields
| payload field | Source column | Example | Why it is its own field |
|---|---|---|---|
| applications | Applications | `["L1"]` | Measures filter by application type. |
| category | Application Type | `L` | Landlord vs tenant vs co-op applications. |
| doctype | Document Type | `ExParte Order` | Lets measures count first decisions only (Order, ExParte Order) and leave out review and amended orders, which are second documents on a case already decided. |
| nonpayment | derived: `L1` in applications | `true` | Core financial-distress signal for Project 3. |
| rentowed | derived: any of `L1`, `L9` | `true` | Unpaid rent owed by a current tenant: L1 plus L9 (rent owed, no eviction sought). L10 (money owed by a former tenant, 285 orders) is left out because it is placed at a unit the tenant has already left. L4 (breach of a settlement, 2,051 orders) is not included because whether it concerns payment is only in the PDF. Pod 1 decision, 2026-11-19. |
| eviction | derived: any of `L1`, `L2`, `L4` | `true` | Landlord applications to evict (Project 1). L3 (340 orders) is left out: it rests on the tenant's own notice or agreement to leave, a consensual ending rather than an eviction. Pod 1 decision, 2026-11-19. |
| multiunit | derived: unit column says "Multiple Rental Units" | `false` | Marks building-wide orders (mostly L5 rent increases above the guideline), which cover many units at once. |
| documentid | Document ID | `DOC-7062860` | Join key to the PDF for the NLP phase. |

### Dataset 2: Neighbourhood Profiles 2021
| events column | Required | What this column is for | Source field or rule | Why |
|---|---|---|---|---|
| event_id | Yes | Stable id | `uuid5(namespace, "neighbourhood_profiles:2021:" + code)` | Census year + neighbourhood code is unique and stable. Leaves room for a future 2026 profile. |
| source | Yes | Pipeline name | `neighbourhood_profiles` | |
| anon_id | Yes | Neighbourhood key | SHA-256 of `NEIGHBOURHOOD|` + code (first 16 hex characters) | Aggregate data; no person involved. The hash only gives each neighbourhood a stable key. |
| site_id | Yes | Place | ward containing the neighbourhood's interior point (`ward_01`…`ward_25`) | Pod-wide join unit. Ward measures do not rely on it; they split neighbourhoods across wards (section 2). |
| zone | No | Finer place | neighbourhood code, e.g. `001` | The neighbourhood is the true unit of this data. |
| event_time | Yes | When | Census day 2021-05-11 → UTC | |
| modality | Yes | Kind of row | `census_profile` | |
| text_input | No | Label | TSNS 2020 designation | City's official status label for the neighbourhood. |
| payload | No | Facts | see below | |
| consent_method | Yes | How consent was obtained | `public_data` | Open government data. |
| consent_scope | Yes | What the row may be used for | `["analytics","research"]` | Template value for City open data. |
| privacy_token | Yes | Privacy marker | `public` | Template value for City open data. |
| geo_json | No | Resolver result | neighbourhood code and name, ward code/name/label, `resolution = neighbourhood`, coordinates null | No point location; the unit is an area. |

#### Payload fields
| payload field | Source row (label) | Example | Why it is its own field |
|---|---|---|---|
| population | Total - Age groups of the population | 33300 | Denominator |
| seniors | 65 years and over (under age groups) | 5360 | Vulnerable cohort |
| households | Total - Private households by tenure | 10700 | Denominator |
| owners | Owner | 6995 | Tenure mix |
| renters | Renter | 3705 | Denominator for eviction rates |
| medianincome | Median total income of household in 2020 ($) | 92000 | Income level (not summable) |
| lowincome | Prevalence of low income, LIM-AT (%) | 8.7 | Financial vulnerability |
| loneparent | One-parent-family households | 1330 | Vulnerable cohort |
| subsidized | % of tenant households in subsidized housing | 13.2 | Safety-net coverage |
| rentburden | % of tenant households spending 30%+ on shelter | 34.1 | Affordability stress |
| renterneed | % of tenant households in core housing need | 26.9 | Housing need |
| recentimmigrants | Immigrants 2016 to 2021 | 2330 | Vulnerable cohort |
| visibleminority | Total visible minority population | 28035 | Equity analysis |
| unemployment | Unemployment rate | 14.3 | Financial vulnerability |
| suppressed | (derived) names of hidden fields | `[]` | Distinguishes hidden from zero |

## 4. Sample mapped data

### Dataset 1: LTB Order Catalogue
Resource or file: "LTB Orders: Jan 2026 – Dec 2026", CKAN resource `86e75d11-1c2c-4cd9-9b0d-9fccec302b30`
Grain: one event per order document.

Source row, as published (names redacted; unit number and postal code masked in this report; the other name columns, the second and complex address columns and the PDF link column are left out):

| File Number | Applications | Application Type | Rental Unit Address | Landlord Name | Tenant Name | Document Type | Order Date | Document ID |
|---|---|---|---|---|---|---|---|---|
| LTB-L-091651-25 | L1 | L | [unit]-70 STEVENVALE DR, SCARBOROUGH, ON M1G *** | [REDACTED] | [REDACTED] | ExParte Order | 2026-01-02 | DOC-7062860 |

Mapped event:

```json
{
  "event_id": "0e801cd9-58ba-50f2-a945-79d0d9cf8c1f",
  "source": "ltb_orders",
  "anon_id": "085201052a3ad0d1",
  "site_id": "ward_24",
  "zone": "141",
  "event_time": "2026-01-02T05:00:00Z",
  "modality": "ltb_order",
  "text_input": "L1",
  "payload": {
    "applications": ["L1"],
    "category": "L",
    "doctype": "ExParte Order",
    "documentid": "DOC-7062860",
    "eviction": true,
    "multiunit": false,
    "nonpayment": true,
    "rentowed": true
  },
  "consent_method": "public_data",
  "consent_scope": ["analytics", "research"],
  "privacy_token": "public",
  "geo_json": {
    "latitude": 43.758932781688,
    "longitude": -79.2213644917777,
    "neighbourhood_code": "141",
    "neighbourhood_name": "Golfdale-Cedarbrae-Woburn",
    "postal_prefix": "M1G",
    "resolution": "address_point",
    "street": "STEVENVALE DR",
    "ward_code": "24",
    "ward_label": "ward_24",
    "ward_name": "Scarborough-Guildwood"
  }
}
```

The file number ends in `-25` (filed in 2025) while the order is dated 2026. `event_time` is the order date.

### Dataset 2: Neighbourhood Profiles 2021
Resource or file: `nbhd_2021_census_profile_full_158model.xlsx`, CKAN resource `19d4a806-7385-4889-acf2-256f1e079060`
Grain: one event per neighbourhood.

Source row, as published. The sheet has one column per neighbourhood, so this is neighbourhood 1's column (selected rows):

| Characteristic (sheet row) | West Humber-Clairville |
|---|---|
| Neighbourhood Number (2) | 1 |
| TSNS 2020 Designation (3) | Not an NIA or Emerging Neighbourhood |
| Total - Age groups of the population (4) | 33300 |
| 65 years and over (20) | 5360 |
| Total - Private households by tenure (300) | 10700 |
| Renter (302) | 3705 |
| Prevalence of low income, LIM-AT (%) (179) | 8.7 |
| % of tenant households spending 30% or more… (378) | 34.1 |
| Unemployment rate (1972) | 14.3 |

Mapped event:

```json
{
  "event_id": "b61021ef-bfb1-5f3a-bc72-9136ff2ed551",
  "source": "neighbourhood_profiles",
  "anon_id": "edf6b7b55ee6c783",
  "site_id": "ward_01",
  "zone": "001",
  "event_time": "2021-05-11T04:00:00Z",
  "modality": "census_profile",
  "text_input": "Not an NIA or Emerging Neighbourhood",
  "payload": {
    "population": 33300, "seniors": 5360, "households": 10700,
    "owners": 6995, "renters": 3705, "medianincome": 92000,
    "lowincome": 8.7, "loneparent": 1330, "subsidized": 13.2,
    "rentburden": 34.1, "renterneed": 26.9, "recentimmigrants": 2330,
    "visibleminority": 28035, "unemployment": 14.3, "suppressed": []
  },
  "consent_method": "public_data",
  "consent_scope": ["analytics", "research"],
  "privacy_token": "public",
  "geo_json": {
    "street": null, "postal_prefix": null,
    "neighbourhood_code": "001", "neighbourhood_name": "West Humber-Clairville",
    "ward_code": "01", "ward_name": "Etobicoke North", "ward_label": "ward_01",
    "longitude": null, "latitude": null, "resolution": "neighbourhood"
  }
}
```

## 5. Measures

| measure_key | Modality | Question | Field and stat | First result | What the result leaves out |
|---|---|---|---|---|---|
| ltb_order_count | ltb_order | How many orders were issued in this place and window? | count of events | Toronto, Jan 2026: **2,782**; Jan–Jul 2026: **17,143** | 424 orders not placed in a ward; counts documents, not cases (15,569 distinct files). Includes 191 building-wide orders (payload.multiunit). |
| ltb_order_count (applications=["L1"]) | ltb_order | How many orders involve non-payment of rent? | count where applications ∋ L1 | Ward 7, Jan–Jul: **867** of 1,238 | Orders, not filings; filings that settled before an order are missing. |
| ltb_nonpayment_share | ltb_order | What share of orders are non-payment? | L1 count ÷ all orders | Toronto Jan–Jul: **0.542** (9,300 / 17,143) | Includes ex parte, review and amended orders. Counts L1 only: with L9 (payload.rentowed) the share is 0.551 (9,454). L4 settlement breaches (2,051), often from L1 payment plans, are not counted. |
| orders_per_1000_renters (indicator function, not a registered measure), `kind="eviction"` (Project 1) | ltb_order + census_profile | Where are eviction orders highest relative to the number of renters? | orders with an L1, L2 or L4 application ÷ renter households × 1,000; first decisions only (Order, ExParte Order); building-wide orders left out | Toronto: **22.9** (12,769 orders). Highest wards: 7 Humber River–Black Creek 61.6; 1 Etobicoke North 42.3; 5 York South-Weston 38.3. Lowest: 10 Spadina–Fort York 9.6. Highest neighbourhoods (1,000+ renter households): 022 Humbermede 75.2; 113 Weston 64.6; 154 Oakdale-Beverley Heights 62.8 | Seven months of 2026 orders over 2021 renter counts, so not an annual rate. Neighbourhoods that cross a ward line are split by their share of City address points (56 touch more than one ward and are split; 37 of them have under 90% of their address points in one ward). The 424 unplaced orders are in the Toronto figure but in no ward or neighbourhood. Each result carries a 95% range and a low_confidence flag (fewer than 50 orders or 1,000 renter households): 57 of 158 neighbourhoods are flagged for the eviction rate, 87 for the non-payment rate. |
| orders_per_1000_renters (indicator function, not a registered measure), `kind="nonpayment"` (Project 3) | ltb_order + census_profile | Where are non-payment (L1) orders highest relative to the number of renters? | orders with an L1 application ÷ renter households × 1,000; same rules as above | Toronto: **15.8** (8,824 orders). Highest wards: 7 46.9; 1 29.0; 5 28.1. Lowest: 10 6.0. Highest neighbourhoods (1,000+ renter households): 022 Humbermede 65.8; 113 Weston 53.4; 154 Oakdale-Beverley Heights 49.5 | The project lead's financial-distress measure, in place of EPIC and Rent Bank data. Orders come after the distress, so this is not an early-warning signal. Same caveats as the eviction rate. |
| orders_per_1000_renters (indicator function, not a registered measure), `kind="all"` (background) | ltb_order + census_profile | How many LTB orders of any kind are there per 1,000 renters? | all orders ÷ renter households × 1,000 | Toronto: 30.7; from 68.9 (Ward 7) to 17.7 (Ward 10) | Includes tenant (T) and co-op (C) applications, building-wide orders and review or amended orders, so it is not a distress rate. Background only. |
| census_value (field=renters) | census_profile | How many renter households are in the place? | sum of `payload.renters` | Toronto: **557,980**; missing_count 0 | Census sample rounding; 2021 snapshot. |
| census_value (field=rentburden) | census_profile | What share of tenants spend 30%+ of income on shelter? | renter-weighted mean of `payload.rentburden` | Ward 7: **32.5%** (7 neighbourhoods, 4 of them shared with neighbouring wards); missing_count 0 | Ward share by address points is a proxy for where renters live; a weighted mean of neighbourhood rates, not a recomputed census rate. |
| census_value (field=medianincome) | census_profile | Median household income | — | Null for a ward or the city, by design; the published value for a single neighbourhood (zone) | Medians cannot be combined across neighbourhoods; use neighbourhood level. |

### Orders per ward per month (`ltb_order_count`, by order date, Toronto local months, 2026)
| Ward | Jan | Feb | Mar | Apr | May | Jun | Jul | Total | Lowest–highest month |
|---|---|---|---|---|---|---|---|---|---|
| 01 Etobicoke North | 138 | 109 | 129 | 117 | 92 | 99 | 108 | 792 | 92–138 (41% of mean) |
| 02 Etobicoke Centre | 96 | 67 | 87 | 71 | 78 | 69 | 78 | 546 | 67–96 (37% of mean) |
| 03 Etobicoke-Lakeshore | 134 | 110 | 116 | 106 | 98 | 110 | 107 | 781 | 98–134 (32% of mean) |
| 04 Parkdale-High Park | 101 | 95 | 121 | 125 | 109 | 110 | 105 | 766 | 95–125 (27% of mean) |
| 05 York South-Weston | 181 | 146 | 133 | 153 | 136 | 150 | 159 | 1,058 | 133–181 (32% of mean) |
| 06 York Centre | 121 | 107 | 100 | 98 | 110 | 102 | 100 | 738 | 98–121 (22% of mean) |
| 07 Humber River-Black Creek | 186 | 162 | 173 | 179 | 182 | 189 | 167 | 1,238 | 162–189 (15% of mean) |
| 08 Eglinton-Lawrence | 76 | 73 | 76 | 68 | 66 | 85 | 81 | 525 | 66–85 (25% of mean) |
| 09 Davenport | 89 | 94 | 87 | 79 | 85 | 89 | 98 | 621 | 79–98 (21% of mean) |
| 10 Spadina-Fort York | 148 | 106 | 132 | 112 | 122 | 111 | 99 | 830 | 99–148 (41% of mean) |
| 11 University-Rosedale | 112 | 75 | 105 | 87 | 101 | 100 | 101 | 681 | 75–112 (38% of mean) |
| 12 Toronto-St. Paul's | 150 | 111 | 102 | 136 | 113 | 118 | 124 | 854 | 102–150 (39% of mean) |
| 13 Toronto Centre | 205 | 162 | 195 | 155 | 171 | 168 | 169 | 1,225 | 155–205 (29% of mean) |
| 14 Toronto-Danforth | 65 | 64 | 63 | 54 | 57 | 81 | 68 | 452 | 54–81 (42% of mean) |
| 15 Don Valley West | 84 | 51 | 66 | 52 | 58 | 82 | 70 | 463 | 51–84 (50% of mean) |
| 16 Don Valley East | 145 | 98 | 115 | 91 | 100 | 124 | 90 | 763 | 90–145 (50% of mean) |
| 17 Don Valley North | 89 | 56 | 89 | 57 | 80 | 68 | 54 | 493 | 54–89 (50% of mean) |
| 18 Willowdale | 78 | 63 | 62 | 63 | 59 | 79 | 62 | 466 | 59–79 (30% of mean) |
| 19 Beaches-East York | 96 | 88 | 85 | 93 | 82 | 100 | 100 | 644 | 82–100 (20% of mean) |
| 20 Scarborough Southwest | 100 | 90 | 86 | 106 | 93 | 86 | 69 | 630 | 69–106 (41% of mean) |
| 21 Scarborough Centre | 114 | 102 | 96 | 109 | 97 | 91 | 81 | 690 | 81–114 (33% of mean) |
| 22 Scarborough-Agincourt | 54 | 47 | 65 | 50 | 58 | 47 | 56 | 377 | 47–65 (33% of mean) |
| 23 Scarborough North | 25 | 29 | 45 | 22 | 29 | 22 | 32 | 204 | 22–45 (79% of mean) |
| 24 Scarborough-Guildwood | 92 | 79 | 70 | 85 | 82 | 96 | 88 | 592 | 70–96 (31% of mean) |
| 25 Scarborough-Rouge Park | 46 | 32 | 46 | 33 | 44 | 49 | 40 | 290 | 32–49 (41% of mean) |
| Unresolved | 57 | 52 | 72 | 67 | 52 | 71 | 53 | 424 | 52–72 (33% of mean) |
| **Toronto total** | 2,782 | 2,268 | 2,516 | 2,368 | 2,354 | 2,496 | 2,359 | 17,143 | 2,268–2,782 (21% of mean) |

Counts are order documents (including ex parte, review and amended orders), not filings or cases.

### What we noticed
Toronto issues roughly 2,250–2,800 LTB orders a month, and more than half involve non-payment of rent. Relative to renters, evictions are uneven across the city: 22.9 eviction orders per 1,000 renter households citywide for January–July (first decisions only). Ward 7 (Humber River–Black Creek) is highest at 61.6, about 45% above the next ward (Ward 1, 42.3) and more than six times Ward 10 (Spadina–Fort York, 9.6). The non-payment (L1) rate has the same top wards and the same lowest ward: Ward 7 46.9, Ward 1 29.0, Ward 5 28.1, Ward 10 6.0 (Toronto 15.8). At neighbourhood level, where no ward approximation is needed, the highest eviction rates are Humbermede (75.2), Weston (64.6) and Oakdale-Beverley Heights (62.8). Counting every LTB order (30.7 citywide) gives the same top three wards, so the definition changes the size of the rates but not where they are highest.

By month (table above), Ward 7 is both high and steady (162–189 orders a month), so its lead is not a one-month spike. January is the highest month citywide (2,782) and in many wards. With no earlier January to compare against, we cannot tell whether that is seasonal or a backlog effect. Small wards swing a lot from month to month: Scarborough North ranges from 22 to 45, a spread of 79% of its average. Monthly counts at ward level are too thin there to read changes from, and quarterly windows would be more stable.

Seven months is too short to separate a trend from monthly noise. Counting distinct case files instead of documents lowers all-order ward rates by 6–12% and leaves the top four wards in the same order (Ward 7: 64.3). The 95% ranges of the top neighbourhoods overlap (Humbermede 65.9–85.6, Weston 57.8–71.9), so even their order is not certain; Ward 7's range (58.1–65.4) stays well above every other ward. 57 of 158 neighbourhoods have too few orders or renters for a reliable eviction rate and are flagged low_confidence.

On the census side, all 158 neighbourhoods loaded with no hidden values in the 14 chosen fields, and every neighbourhood is linked to a ward; their renter households are the denominator of every rate above. Next question: which census fields (low income, rent burden, core housing need) best explain the spread in eviction rates? The same fields will be used to cluster neighbourhoods for Project 1.

## 6. Conclusion

### Ready to use
#### Dataset 1: LTB Order Catalogue
17,143 Toronto order events, January–July 2026, with application type, document type and order date. 97.5% are placed in a ward and neighbourhood (zone) with building coordinates. ltb_order_count and ltb_nonpayment_share are registered measures (also callable with python -m measures.run). The two orders_per_1000_renters rates (eviction for Project 1, non-payment for Project 3) are a Python function in measures/library.py built from ltb_order_count and census_value, not a registered measure. All of them work for any ward, neighbourhood or the city, and any date window. Re-runs are idempotent, remove events the source no longer contains, work offline from the cached files, and download the file again when the publisher updates it. No personal names are stored.

#### Dataset 2: Neighbourhood Profiles 2021
158 neighbourhood events for 2021 with 14 vulnerability fields and the TSNS label, each linked to a ward and neighbourhood code. `census_value` returns neighbourhood, ward or city sums and denominator-weighted rates with `missing_count`, splitting neighbourhoods that cross ward lines.

### Treat as provisional
#### Dataset 1: LTB Order Catalogue
- Events are orders, not filings, and one case can have several documents (17,143 documents from 15,569 files; 1,413 files have more than one). The two rates count first decisions only; by case file, all-order ward rates fall 6–12% and the ward ranking at the top is unchanged.
- 424 Toronto orders (2.5%) are `toronto_unresolved`.
- Only seven months of data. The pipeline downloads the file again when the publisher updates it; orders dated outside 2026 are dropped until the project widens ORDER_YEARS in etl/pipelines/ltb_orders.py.
- Building coordinates come from the City address list. A small number of matches could be the wrong building where street names repeat across the former municipalities (37 ambiguous cases were left unresolved instead). The automated cross-checks (100% ward/boundary agreement; 97.7% former-municipality agreement) support the matching but do not prove every building is right. Spot-check of 20 random orders (`data/spotcheck/ltb_address_spotcheck.csv`, a local file git does not track: `python -m etl.run validate` draws the 20-order sample, and the OpenStreetMap comparison was a one-off check whose script is not in the repo), each compared on 2026-11-15 with an independent geocode from OpenStreetMap (Nominatim): **19/20 confirmed, 1 boundary case**. 18 matched the same building number within 26 m (median 6.5 m) and in the same ward; one could only be confirmed at street level (61 m, same ward); one sits on the Ward 10/13 boundary – OSM's point is 108 m away in Ward 13, while the City's own address record, which the pipeline uses, assigns Ward 10. No wrong building was found. The check was automated against OSM, not a visual inspection. Twenty orders is a small sample: 19/20 is consistent with a true match rate anywhere from about 76% to 99%, and the sample covers placed orders only, so it says nothing about the 424 unplaced ones.

#### Dataset 2: Neighbourhood Profiles 2021
- Ward figures split each of the 56 neighbourhoods that cross a ward line (37 of them have under 90% of their address points in one ward) by the share of its City address points in each ward. Address points include some non-residential addresses, so this is a proxy for where renters live; exact ward figures would need the City's separate Ward Profiles dataset.
- Unemployment is a share of the labour force, which is not stored, so population is used as a close proxy for its weight.
- One snapshot (2021) used as a denominator for 2026 events: renter counts will have changed.
- Percentages are averaged over neighbourhoods, each weighted by its own census denominator (renter households for tenant shares, population for low income and unemployment), not recomputed from census microdata.

### Not claimed
#### Dataset 1: LTB Order Catalogue
No eviction reasons beyond the application type, no rent or arrears amounts, and no eviction outcomes. Those need the PDF/NLP phase. No trend or seasonality claims before 2026. No statement about individual landlords or tenants.

#### Dataset 2: Neighbourhood Profiles 2021
No trends over time, nothing below neighbourhood level, and no ward-level median income. No claims about individual households.
