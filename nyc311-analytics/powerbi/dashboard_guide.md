# How the Power BI Report Was Built

## Opening the report

`NYC311_Dashboard.pbip` is saved as a **Power BI Project** rather than a `.pbix`, so the semantic model
(TMDL) and report pages (PBIR) are plain text that can be reviewed and diffed in git.

1. Run the Python pipeline first so `data/model/` contains the CSVs (see the main README).
2. Open `NYC311_Dashboard.pbip` in Power BI Desktop.
3. **Transform data → Edit parameters** and point `DataFolder` at your `data/model/` folder
   (keep the trailing backslash), then click **Refresh**.

---

## Step 1 — Load the data

1. **Home → Transform data → Manage parameters → New**: a Text parameter `DataFolder` holding the path to
   `data/model/`. Every query reads from it, so moving the project means changing one value.
2. Create a blank query `LoadCsv(fileName, columnTypes)` that reads `DataFolder & fileName` with
   `Csv.Document`, promotes headers, turns empty strings into `null`, and applies the column types with
   the `en-US` culture. Each table is then one line, e.g. `LoadCsv("dim_agency.csv", {...})`.
3. Load all eight files in `data/model/`: `fact_service_requests`, `dim_date`, `dim_complaint`,
   `dim_agency`, `dim_location`, `dim_location_type`, `dim_channel`, `dim_borough`, with explicit types:

   | Columns | Type |
   |---|---|
   | All `*_key` columns, `created_hour`, `year`, `month_number`, `weekday_number`, `population_2020` | Whole Number |
   | All `is_*` columns, `borough_was_inferred` | True/False |
   | `resolution_hours`, `latitude`, `longitude` | Decimal Number |
   | `dim_date[date]` | Date |
   | `incident_zip`, `council_district`, `police_precinct` | **Text** (stop Power BI turning ZIPs into numbers) |

4. **Close & Apply.** The fact table (3.6M rows) takes a minute or two.

> Talking point: *"I typed columns explicitly in Power Query instead of trusting auto-detect — ZIP codes
> would otherwise become integers and lose leading zeros, and booleans would load as text. Empty CSV
> fields are converted to null first, otherwise they become type-conversion errors."*

## Step 2 — Build the model (Model view)

Create these relationships (all **Many-to-one, single direction**, dimension → fact):

| From (many) | To (one) | Active |
|---|---|---|
| `fact_service_requests[created_date_key]` | `dim_date[date_key]` | ✅ |
| `fact_service_requests[closed_date_key]` | `dim_date[date_key]` | ❌ inactive (dashed) |
| `fact_service_requests[complaint_key]` | `dim_complaint[complaint_key]` | ✅ |
| `fact_service_requests[agency_key]` | `dim_agency[agency_key]` | ✅ |
| `fact_service_requests[location_key]` | `dim_location[location_key]` | ✅ |
| `fact_service_requests[location_type_key]` | `dim_location_type[location_type_key]` | ✅ |
| `fact_service_requests[channel_key]` | `dim_channel[channel_key]` | ✅ |
| `dim_location[borough]` | `dim_borough[borough]` | ✅ |

Then:
- Select `dim_date` → **Table tools → Mark as date table** → `date`.
- Sort `dim_date[month_name]` by `month_number` and `weekday_name` by `weekday_number` (**Column tools → Sort by column**).
- Hierarchies: `dim_complaint`: category → type → descriptor. `dim_location`: borough → community_board → incident_zip. `dim_date`: year → quarter → month_name → date.
- Set **Data category**: `incident_zip` = Postal code, `borough` = County, `latitude`/`longitude` = Latitude/Longitude.
- Hide all `*_key` columns from report view (right-click → Hide in report view).

> Talking point: *"Star schema with a role-playing date dimension. The closed-date relationship is
> inactive and I activate it with `USERELATIONSHIP` to compare intake vs. closures."*

## Step 3 — Measures

**Home → Enter data**, create an empty table named `_Measures`, then add every measure from
[`measures.dax`](measures.dax) (**New measure**, paste one at a time). Format:
- `%` measures → Percentage, 1 decimal
- `Median Resolution Days`, `P90 Resolution Days` → Decimal, 1 decimal
- Counts → Whole number with thousands separator

## Step 4 — Report pages

Canvas 1920 × 1080, light grey page background, white cards with a thin border. Every page starts with a
dark-blue title bar (text box) and a row of dropdown slicers.

### Page 1 — Executive Overview
| Visual | Fields |
|---|---|
| Slicers | `year_month`, `borough`, `complaint_category`, `agency` |
| 5 KPI cards | `Total Requests`, `% Closed`, `Median Resolution Days`, `% Resolved Within 7 Days`, `Bulk Submissions` |
| Line chart | X: `dim_date[date]`; Y: `Total Requests` |
| Bar chart | `complaint_type` by `Requests (Top 10 Complaint Types)`, which returns blank outside the top 10 so the ranking follows the slicers |
| Stacked column | X: `year_month`; Y: `Total Requests`; Legend: `complaint_category` |
| Donut | `channel` by `Total Requests` |

### Page 2 — Geography
| Visual | Fields |
|---|---|
| Slicers | `year_month`, `complaint_category`, `agency` |
| Bar chart | `borough` by `Requests per 1,000 Residents` |
| Column chart | `borough` by `Median Resolution Days` |
| Table | `community_board`, `Total Requests`, `Median Resolution Days`, `% Resolved Within 7 Days` |
| Treemap | `complaint_category` by `Total Requests` |

### Page 3 — Agency Performance
| Visual | Fields |
|---|---|
| Slicers | `year_month`, `borough`, `complaint_category` |
| Clustered bar | `agency` by `Median Resolution Days` and `P90 Resolution Days` |
| 100% stacked bar | `agency` by `Total Requests`, Legend: `resolution_bucket` |
| Scatter | Values: `complaint_type`; X: `Total Requests`; Y: `Median Resolution Days`. High-volume *and* slow types sit top-right |
| Line chart | `year_month`: `Total Requests` vs `Requests Closed (by Close Date)`. Visual-level filter `dim_date[year] = 2025`: requests filed in 2025 keep closing in 2026, and without the filter the axis runs on into a misleading cliff |

### Page 4 — Time Patterns
| Visual | Fields |
|---|---|
| Slicers | `borough`, `complaint_category`, `agency` |
| Matrix heatmap | Rows: `weekday_name`; Columns: `created_hour`; Values: `Total Requests`; Cell elements → background colour gradient (white → blue) |
| Line chart | `date` by `Heat/Hot Water Requests` |
| Column chart | `month_name` by `Noise Requests` |

### Page 5 — Data Quality
| Visual | Fields |
|---|---|
| 6 cards | `All Requests (incl. Bulk)`, `Bulk Share %`, `Auto-Closed Requests`, `Closed Before Created`, `Status Inconsistencies`, `% Rows With Any Quality Flag` |
| Column chart | `date` by `Bulk Submissions` (columns, not a line: the activity is bursty and a line would imply activity between bursts) |
| Table | `agency`, `All Requests (incl. Bulk)`, `Auto-Closed Requests`, `Status Inconsistencies`, `Closed Before Created` |
| Text box | Summary of the cleaning rules from [`docs/cleaning_log.md`](../docs/cleaning_log.md) |

Rename raw column headers in each visual (**Rename for this visual**): `community_board` → Community district,
`weekday_name` → Weekday, `created_hour` → Hour, `agency` → Agency.

## Lessons from building it

- `Requests per 1,000 Residents` needs `TREATAS`: `dim_borough` filters `dim_location`, not the reverse,
  so a plain `SUM(dim_borough[population_2020])` divided every borough by the whole city's population.
- A decomposition tree was the first choice for "what drives volume", but it opens collapsed, so in a
  static screenshot it shows a single bar. The treemap communicates the same split at a glance.
- `Stale Closures` (> 2 years) can't occur yet in 2025 data, so it was left off the quality table.

## Possible extensions
- Tooltip page (Page information → Allow use as tooltip) showing median resolution and top descriptor.
- Drill-through "Complaint Detail" page with `complaint_type` as the drill-through field.
- Bookmarks + buttons to toggle "including / excluding bulk submissions" on the overview.
- **Publish → Publish to web** (needs a Power BI account) and link it from the README.
