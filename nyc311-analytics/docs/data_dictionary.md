# Data Dictionary

Star schema produced by `scripts/build_star_schema.py` (CSV files in `data/model/`, same tables in
`data/model/nyc311.db`).

```
                    dim_date  (created_date_key: active, closed_date_key: inactive)
                        │
 dim_complaint ──┐      │      ┌── dim_location ── dim_borough
 dim_agency ─────┼── fact_service_requests ──┼── dim_location_type
 dim_channel ────┘                           └
```

## fact_service_requests — one row per 311 request

| Column | Type | Description |
|---|---|---|
| unique_key | text | 311 request ID (primary key) |
| created_date_key | int | `yyyymmdd` → `dim_date.date_key` (active relationship) |
| created_hour | int | Hour of day 0–23; blank for date-only timestamps |
| closed_date_key | int | `yyyymmdd` → `dim_date.date_key` (inactive relationship; use `USERELATIONSHIP`) |
| complaint_key | int | → `dim_complaint` |
| agency_key | int | → `dim_agency` |
| location_key | int | → `dim_location` |
| location_type_key | int | → `dim_location_type` |
| channel_key | int | → `dim_channel` |
| status | text | Closed, In Progress, Pending, Assigned, Open, Started, … |
| is_closed | bool | Status is Closed **and** a valid close timestamp exists |
| resolution_hours | decimal | Hours from creation to close; blank when not measurable |
| resolution_bucket | text | Banded resolution time, or `Not measurable` |
| latitude, longitude | decimal | Validated to the NYC bounding box; blank otherwise |
| is_bulk_submission | bool | Request from an automated/serial bulk source (see cleaning log rule 17) |
| is_auto_closed | bool | Closed within 60 seconds of creation |
| is_closed_before_created | bool | Source close date preceded creation (close date removed) |
| is_stale_closure | bool | Closed more than 2 years after creation |
| is_status_inconsistent | bool | Status and close date disagree |
| borough_was_inferred | bool | Borough filled in from ZIP code |

## dim_date — calendar (role-playing for created and closed dates)

`date_key`, `date`, `year`, `quarter`, `month_number`, `month_name`, `month_short`, `year_month`,
`week_of_year`, `day_of_month`, `weekday_number` (Mon = 1), `weekday_name`, `weekday_short`,
`is_weekend`, `is_federal_holiday`, `season`, `is_heat_season` (Oct–May, when NYC landlords must provide heat).

## dim_complaint

| Column | Description |
|---|---|
| complaint_key | Surrogate key |
| complaint_category | 11 business groups (Noise, Housing & Buildings, Parking & Vehicles, …) |
| complaint_type | Normalized 311 complaint type |
| descriptor | Sub-type detail (`Not Specified` when blank) |

## dim_agency

`agency_key`, `agency` (code, e.g. `HPD`), `agency_name`.

## dim_location

`location_key`, `borough`, `community_board` (e.g. `Bronx CB 12`; blank for non-district areas),
`incident_zip`, `council_district`, `police_precinct`.

## dim_location_type

`location_type_key`, `location_group` (Residential, Street / Sidewalk, Commercial, …), `location_type`.

## dim_channel

`channel_key`, `channel` (Online, Mobile, Phone, Unknown, Other).

## dim_borough

`borough`, `population_2020` (2020 U.S. Census). Related to `dim_location.borough`; used for per-capita measures.
