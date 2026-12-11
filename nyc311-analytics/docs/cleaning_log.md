# Cleaning Log

Every rule applied in `scripts/clean_311.py`, the problem it fixes, and why it is handled the way
it is. Row counts for each check (raw vs. clean) are in [data_quality_report.md](data_quality_report.md).

**Guiding principle:** a 311 request is a real event even when some of its fields are bad. Rows are
**flagged, not deleted**, unless the row itself is invalid (duplicate key, unparseable creation date).
Flags let the dashboard exclude problem rows from the specific metrics they would distort, while
keeping them countable for the Data Quality page.

## 1. Acquisition

| Decision | Why |
|---|---|
| Pulled one calendar year (2025) | Full seasonality (heat season, summer noise) without an unmanageable 20M+ row history. |
| Downloaded manually from the portal | Filtered on Created Date and used **Export → CSV** to get one file. The portal's display headers ("Created Date") are mapped to the dataset's field names (`created_date`) on load. |
| Kept 20 of 44 columns | Dropped free-text (`resolution_description`), street-level address fields, and sparse vehicle/bridge/taxi fields not used in analysis. |

## 2. Rules

### Identity & dates
| # | Problem found | Rule | Treatment |
|---|---|---|---|
| 1 | Possible duplicate `unique_key` across daily pulls | Keep the last occurrence | Dropped |
| 2 | `closed_date` earlier than `created_date` (e.g. DOT street lights closed 3 days *before* creation) | Impossible timeline | `closed_at` set to null, `is_closed_before_created = True` |
| 3 | Requests closed within 60 seconds of creation (mostly DOHMH rodent reports, DOT/DOB inspections routed to another queue) | System auto-closure, not a real resolution | Kept, `is_auto_closed = True`, excluded from resolution time |
| 4 | Requests closed more than 2 years after creation | Bulk administrative sweeps of stale tickets | Kept, `is_stale_closure = True`, excluded from resolution time |
| 5 | `status = Closed` with no `closed_date` (mostly DHS), and open statuses with a `closed_date` | Contradictory fields | `is_closed` requires **both**; `is_status_inconsistent = True` |
| 6 | DOHMH logs some requests with a date but no time (exactly `00:00:00`) | Would fake a midnight spike in hour-of-day charts | `created_hour` set to null for those rows |
| 7 | `due_date` is ~99.7% null | Too sparse to be useful | Column dropped |

### Categories
| # | Problem found | Rule | Treatment |
|---|---|---|---|
| 8 | Same complaint type in different casing (`PLUMBING` / `Plumbing`, `ELEVATOR` / `Elevator`) — HPD submits in upper case | Title-case ALL-CAPS values, collapse whitespace | Merged |
| 9 | 150+ complaint types — too many for a dashboard | Rule-based mapping in `scripts/complaint_categories.py` | New `complaint_category` (11 groups); unmapped types are printed on every run so new ones aren't silently lumped into "Other" |
| 10 | ~90 overlapping location types (`Residential Building/House`, `RESIDENTIAL BUILDING`, `3+ Family Apt. Building`…) and typos (`Comercial`) | Fix typos, keyword grouping | New `location_group` (7 groups) |
| 11 | Channel values in upper case | Title-case | `Online`, `Mobile`, `Phone`, `Unknown`, `Other` |

### Geography
| # | Problem found | Rule | Treatment |
|---|---|---|---|
| 12 | Out-of-state ZIPs (NJ `07032`, MD `21044`) and malformed ZIPs | Must match NYC ZIP ranges `100xx–104xx`, `110xx–116xx` | Set to null |
| 13 | `borough = Unspecified` | Infer from the ZIP's most common borough in the data | Filled where a ZIP exists (`borough_was_inferred = True`), else `Unknown` |
| 14 | Fake community boards: `0 Unspecified`, `Unspecified STATEN ISLAND`, and codes 26–95 (Joint Interest Areas: large parks, airports) | Only boards 1–18 are real | Others set to null; real ones relabelled `Bronx CB 12` |
| 15 | Coordinates outside the five boroughs | NYC bounding box check | Set to null |
| 16 | `city` holds 50+ neighbourhood/postal names (`JAMAICA`, `ASTORIA`) | Redundant with borough + ZIP | Column dropped |

### The big one: bulk submissions
| # | Problem found | Rule | Treatment |
|---|---|---|---|
| 17 | One location in ZIP 10466 (Bronx CB 12) filed **400–3,900 "Noise - Residential" requests per day** through the mobile app, at a flat ~1,000/hour around the clock | Two-stage rule on ~110 m grid cells (below) | Kept, `is_bulk_submission = True`, excluded from every volume and resolution metric by default |

**The rule:**
1. A grid cell + complaint type is a **bulk source** if it ever exceeds **200 requests in one day**.
2. Every day on which a bulk source exceeds **20 requests** is flagged.

**How the thresholds were chosen:** grouping requests by location + complaint type + day, the
99.9th percentile is 18 requests, which gives the stage-2 cut-off of 20. Across the full year, the
busiest legitimate hotspots top out below 175/day (Citi Field game nights 172, July 4 fireworks 143, an
apartment building without heat 118); the bulk source peaks at 400–5,000. 200 sits in the gap between
the two populations.

**Why two stages:** a first version used a single 200/day cut-off. Validating it on more months
showed the same source continuing on quieter days (80–350/day), which slipped through. A single lower
threshold would have flagged the no-heat building (118/day) too. Identifying the *source* first and
then flagging its active days catches the tail without touching legitimate hotspots. Grid cells of
~110 m (coordinates rounded to 3 decimals) also merge the slightly different geocodes the same
address receives. Over the full year the rule identifies exactly one source (Bronx, ZIP 10466).

**Why it matters:** the rule flags 124,317 rows (3.4% of the year, 13% of January) on 99 days, 59% of
all residential-noise requests from the Bronx. Left in, Bronx CB 12 becomes the busiest district in the
city (199,222 requests, 1.8× the next one) instead of 14th, and "Noise - Residential" comes close to
overtaking Illegal Parking as the top complaint type (462,560 vs. 575,838).

## 3. Derived fields

| Field | Definition |
|---|---|
| `is_closed` | `status = Closed` **and** a valid `closed_at` |
| `resolution_hours` | `closed_at − created_at`, only when closed and not auto-closed, stale, or bulk |
| `resolution_bucket` | `< 1 hour`, `1-24 hours`, `1-3 days`, `3-7 days`, `7-30 days`, `30+ days`, `Not measurable` |
| `created_hour` | Hour of creation (null for date-only timestamps) |
| `complaint_category` | Business grouping of `complaint_type` |
| `location_group` | Business grouping of `location_type` |
