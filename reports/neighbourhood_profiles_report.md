# Neighbourhood Profiles 2021 – Dataset Pipeline Report

> This is a per-dataset extract of `pod1_pipeline_report.md`, Pod 1's report on the template (one report per team pipeline, both datasets). It carries the same text for this dataset; if a figure changes, change both files.

| | |
|---|---|
| Team | Pod 1 – Tenant Vulnerability & Distress Intelligence |
| Members | Etim Marybright Ekpenyong (Integration Lead), Maivi Jackson Kalisto (Data Engineer), Iwodi Simon (Data Engineer), Johnson Cindy (Spatial Lead), Julius Kategaya (Data Analyst), Abraham Bol Maluk (Validation & QA) |
| Pipeline commands | `python -m etl.run neighbourhood_profiles` |
| Dataset name | Neighbourhood Profiles (2021 Census, 158-neighbourhood model) |
| Publisher and link | City of Toronto, Social Development – https://open.toronto.ca/dataset/neighbourhood-profiles/ |
| Date | 2026-11-20 |
| Report status | Draft |

## 1. Introduction

### The source
The City of Toronto publishes Statistics Canada census data re-tabulated to its 158 social-planning neighbourhoods. We load the XLSX resource `neighbourhood-profiles-2021-158-model` (CKAN resource `19d4a806-7385-4889-acf2-256f1e079060`, file `nbhd_2021_census_profile_full_158model.xlsx`) through the City CKAN client. It is not in the CKAN datastore, so the file is downloaded. It is refreshed "as available", i.e. once per census. The rows describe the population on **Census day, 11 May 2021**, and income questions refer to **2020**. Earlier profiles (2001–2016) use the old 140-neighbourhood model and are not loaded.

### What it is about
The workbook is wide: each of its 2,603 rows is a census characteristic and each of the 158 columns is a neighbourhood. After loading, **one event is one neighbourhood's profile**. We keep 14 characteristics relevant to tenant vulnerability: population, seniors, households, owners, renters, median household income, low-income prevalence (LIM-AT), lone-parent households, the share of tenant households in subsidized housing, spending 30% or more on shelter, and in core housing need, recent immigrants (2016–2021), visible minority population, and the unemployment rate. The neighbourhood's TSNS 2020 designation (Neighbourhood Improvement Area, Emerging, or neither; two Improvement Area labels add a "formerly" note) is also kept. Statistics Canada hides some cells with markers such as `...`, `..`, `x` or `F`; the pipeline treats any non-numeric value as hidden. None of the 14 chosen characteristics were hidden for any neighbourhood in this release.

### How it can be used
- Rank and cluster neighbourhoods and wards by vulnerability (low income, rent burden, core housing need, recent immigrants), which is the base for Project 1's clustering.
- Denominators for other events, e.g. LTB orders per 1,000 renter households.

It **cannot** answer: change over time (one snapshot); anything below neighbourhood level; or exact ward totals, because neighbourhoods do not nest inside wards.

## 2. Data cleaning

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

### Payload fields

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

### Neighbourhood Profiles 2021 – 158 model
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
| census_value (field=renters) | census_profile | How many renter households are in the place? | sum of `payload.renters` | Toronto: **557,980**; missing_count 0 | Census sample rounding; 2021 snapshot. |
| census_value (field=rentburden) | census_profile | What share of tenants spend 30%+ of income on shelter? | renter-weighted mean of `payload.rentburden` | Ward 7: **32.5%** (7 neighbourhoods, 4 of them shared with neighbouring wards); missing_count 0 | Ward share by address points is a proxy for where renters live; a weighted mean of neighbourhood rates, not a recomputed census rate. |
| census_value (field=medianincome) | census_profile | Median household income | — | Null for a ward or the city, by design; the published value for a single neighbourhood (zone) | Medians cannot be combined across neighbourhoods; use neighbourhood level. |

### What we noticed
All 158 neighbourhoods loaded with no hidden values in the 14 chosen fields, and every neighbourhood was linked to a ward. Combined with LTB events, this gives the denominator for the eviction rate: 22.9 eviction orders per 1,000 renter households citywide, from 9.6 (Ward 10) to 61.6 (Ward 7), and from about 6 to 75 across neighbourhoods with at least 1,000 renter households. Next: test which census fields (low income, rent burden, core housing need) best explain that spread, and cluster neighbourhoods on these fields for Project 1.

## 6. Conclusion

### Ready to use
158 neighbourhood events for 2021 with 14 vulnerability fields and the TSNS label, each linked to a ward and neighbourhood code. `census_value` returns neighbourhood, ward or city sums and denominator-weighted rates with `missing_count`, splitting neighbourhoods that cross ward lines.

### Treat as provisional
- Ward figures split each of the 56 neighbourhoods that cross a ward line (37 of them have under 90% of their address points in one ward) by the share of its City address points in each ward. Address points include some non-residential addresses, so this is a proxy for where renters live; exact ward figures would need the City's separate Ward Profiles dataset.
- Unemployment is a share of the labour force, which is not stored, so population is used as a close proxy for its weight.
- One snapshot (2021) used as a denominator for 2026 events: renter counts will have changed.
- Percentages are averaged over neighbourhoods, each weighted by its own census denominator (renter households for tenant shares, population for low income and unemployment), not recomputed from census microdata.

### Not claimed
No trends over time, nothing below neighbourhood level, and no ward-level median income. No claims about individual households.
