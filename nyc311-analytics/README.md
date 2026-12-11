# NYC 311 Service Requests — End-to-End Analytics (2025)

An end-to-end analytics project on **every NYC 311 service request filed in 2025**: a 3.6M-row CSV export from
NYC Open Data, documented data cleaning, a star-schema data model, SQL analysis, and an interactive Power BI dashboard.

**Business questions**
1. What do New Yorkers complain about, and how does it change across the year?
2. Which boroughs and community districts file the most requests *per resident*?
3. Which agencies and complaint types are slowest to resolve?
4. When (day/hour) do complaints happen, and what does the city's heat season look like in the data?
5. How trustworthy is the raw data — and what has to be fixed before any of the above can be answered?

![Executive overview](powerbi/screenshots/01_overview.jpg)

## Key findings

| | |
|---|---|
| **3.52M** genuine requests in 2025 | after removing 124,317 bulk submissions from a single source (3.4% of raw rows) |
| **98.4%** closed | median time to close **0.3 days**; 83.1% closed within 7 days |
| **1.8×** | the Bronx files 483 requests per 1,000 residents; Staten Island files 270 |
| **22×** | heat/hot-water complaints in January (67,229) vs. July (3,008) |

1. **Parking, not noise, is the top complaint.** Illegal Parking leads with 575,838 requests (16.3%),
   ahead of Residential Noise (338,243) and Heat/Hot Water (315,411). With bulk submissions left in,
   residential noise would close most of that gap (462,560).
2. **Per resident, the Bronx files the most.** Bronx 482.7 per 1,000 residents, Manhattan 426.9,
   Brooklyn 393.2, Queens 364.2, Staten Island 270.3 (2020 Census populations).
3. **Agency speed spans three orders of magnitude.** Median time to close: NYPD 1.2 hours, DEP 25 hours,
   DSNY 33 hours, HPD 3.3 days, DOB 20 days, TLC 70 days.
4. **Noise follows the weekend.** Residential noise complaints on Saturday evening (37,349) are 2.3× those on
   Monday evening, and Sunday 00:00–05:59 (28,379) is the busiest overnight slot of the week. Overall
   volume peaks on weekday mornings, 9–11 am.
5. **The heat season is visible in the data.** Heat complaints collapse after May and jump in mid-October,
   in line with NYC's October–May heat season.
6. **Online is the main channel:** 44.3% of requests, then phone (27.4%) and the mobile app (20.7%).

**Caveats.** "Resolution time" means time until a request is marked closed, which is not the same as the
problem being fixed. Some medians reflect administrative practice rather than service speed:
helicopter-noise complaints (EDC) have a median of about 329 days, consistent with batch closures, and
several DOHMH complaint types close at exactly 60 days (1,440 hours), which looks like an auto-close
timer. 2,432 rows have no borough even after ZIP inference and appear as "Unknown". 2,014 date-only
timestamps have no hour and appear as the unlabeled column in the weekday × hour heatmap.

## Dashboard

| | |
|---|---|
| ![Geography](powerbi/screenshots/02_geography.jpg) | ![Agency performance](powerbi/screenshots/03_agency_performance.jpg) |
| **Geography**: per-capita volume, district table, category treemap | **Agency performance**: median vs. P90, resolution mix, opened vs. closed |
| ![Time patterns](powerbi/screenshots/04_time_patterns.jpg) | ![Data quality](powerbi/screenshots/05_data_quality.jpg) |
| **Time patterns**: weekday × hour heatmap, heat season, noise by month | **Data quality**: what was flagged and why |

## Pipeline

```
NYC Open Data portal ──► data/raw/  (CSV export, 3.6M rows)
   (filter + Export)       │
                           ▼
                    clean_311.py ──► data/processed/service_requests_clean.parquet
                           │          docs/data_quality_report.md
                           ▼
                build_star_schema.py ──► data/model/*.csv  ──► Power BI (powerbi/)
                           │             data/model/nyc311.db
                           ▼
                   run_analysis.py ──► docs/insights.md  (sql/analysis.sql)
```

| Stage | What happens |
|---|---|
| **Extract** | Filtered the dataset on the NYC Open Data portal to requests created in 2025 and exported it as CSV (3,646,511 rows). |
| **Clean** | 17 documented rules: deduplication, impossible timelines, auto-closures, case-variant merging, ZIP/borough/community-board validation, geo-bounds checks, and detection of **bulk submissions**. Rows are flagged rather than deleted. See [docs/cleaning_log.md](docs/cleaning_log.md). |
| **Model** | Star schema: one fact table, seven dimensions, role-playing date dimension (created vs. closed). See [docs/data_dictionary.md](docs/data_dictionary.md). |
| **Analyze** | 10 SQL queries (window functions, medians/percentiles, per-capita rates) → [docs/insights.md](docs/insights.md). |
| **Visualize** | 5-page Power BI report (47 visuals, 32 DAX measures) built in Power BI Desktop and saved as a Power BI Project (TMDL model + PBIR report) so it diffs cleanly in git → [powerbi/](powerbi/), [measures.dax](powerbi/measures.dax), [build notes](powerbi/dashboard_guide.md). |

## The data-quality story

The most important finding came from cleaning, not charting. A single location in the Bronx
(ZIP 10466) submitted **hundreds to thousands of identical "Noise - Residential" requests per day** via
the mobile app, at a flat rate around the clock: 124,317 requests on 99 days, 59% of all residential-noise
requests from the Bronx. Left in, it makes Bronx Community Board 12 the busiest district in the city
(199,222 requests, 1.8× the next one); without it, CB 12 ranks 14th. The detection rule is two-stage: find
locations that ever exceed 200 identical requests in a day (the busiest legitimate hotspots, such as Citi
Field game nights or July 4 fireworks, peak below 175), then flag every day those sources exceed 20. Both thresholds
come from the data's own distribution, and the first, single-threshold version was revised after it
missed the source's quieter days. Details and before/after counts: [docs/cleaning_log.md](docs/cleaning_log.md),
[docs/data_quality_report.md](docs/data_quality_report.md).

## Repository layout

```
scripts/
  clean_311.py             cleaning & preprocessing rules
  complaint_categories.py  business groupings for complaint and location types
  build_star_schema.py     fact/dimension tables + SQLite database
  run_analysis.py          runs sql/analysis.sql, writes docs/insights.md
sql/analysis.sql           analysis queries
tests/                     unit tests for cleaning rules and the data model
docs/                      cleaning log, data dictionary, data-quality report, SQL results
powerbi/                   NYC311_Dashboard.pbip (open this), DAX measures, build notes, screenshots
```

## Reproduce it

1. Open the [dataset on NYC Open Data](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9),
   filter **Created Date** to 01/01/2025 through 12/31/2025, then **Export → CSV**.
2. Save the file into `data/raw/` (any file name ending in `.csv`).
3. Run the pipeline:

```powershell
pip install -r requirements-dev.txt
python scripts/clean_311.py
python scripts/build_star_schema.py
python scripts/run_analysis.py
python -m pytest
```

Then open `powerbi/NYC311_Dashboard.pbip` in Power BI Desktop, point the `DataFolder` parameter
(**Transform data → Edit parameters**) at your `data/model/` folder, and click **Refresh**.

## Tech stack

Python (pandas, PyArrow) · SQL (SQLite, window functions) · Power BI (Power Query, star schema, DAX, PBIP/TMDL) · pytest · ruff

## Data source

[311 Service Requests from 2020 to Present](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2020-to-Present/erm2-nwe9),
NYC Open Data. Borough populations: 2020 U.S. Census.
