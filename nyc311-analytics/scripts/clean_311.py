"""Clean and preprocess raw NYC 311 service requests.

Reads every CSV in data/raw/ (the "Export > CSV" file from NYC Open Data), applies the rules documented
in docs/cleaning_log.md, and writes:
  - data/processed/service_requests_clean.parquet   cleaned, analysis-ready rows
  - docs/data_quality_report.md                     before/after data-quality numbers

Usage:
    python scripts/clean_311.py
"""

import argparse
import re
from pathlib import Path

import pandas as pd

from complaint_categories import LOCATION_GROUP_RULES, categorize_complaint_type

BOROUGHS = ["BRONX", "BROOKLYN", "MANHATTAN", "QUEENS", "STATEN ISLAND"]

# Rough bounding box around the five boroughs; points outside it are geocoding errors.
NYC_LATITUDE_RANGE = (40.49, 40.92)
NYC_LONGITUDE_RANGE = (-74.27, -73.68)

# NYC ZIP codes all start with 100-104 (Manhattan/Bronx/Staten Island) or 110-116 (Queens/Brooklyn).
NYC_ZIP_PATTERN = r"^(10[0-4]\d{2}|11[0-6]\d{2})$"

# Community boards 1-18 are real districts; 26-28, 55-56, 64, 80-84 and 95 are "Joint Interest
# Areas" (large parks, airports) that have no community board of their own.
MAX_REAL_COMMUNITY_BOARD = 18

# The portal's CSV export uses display headers ("Created Date") and US 12-hour timestamps; the rest of
# the pipeline uses the dataset's field names ("created_date") and ISO timestamps.
PORTAL_TIMESTAMP_FORMAT = "%m/%d/%Y %I:%M:%S %p"
TIMESTAMP_COLUMNS = ["created_date", "closed_date", "due_date", "resolution_action_updated_date"]

# Closures this fast are system auto-closures (e.g. DOHMH rodent reports routed to an inspection
# queue), not real resolutions, so they would drag every "time to resolve" metric toward zero.
AUTO_CLOSE_THRESHOLD_SECONDS = 60

# Bulk submissions are detected in two stages on ~110 m grid cells (coordinates rounded to 3 dp,
# which also merges the slightly different geocodes one address can get):
#   1. A cell + complaint type is a "bulk source" if it ever exceeds 200 requests in a day.
#      Legitimate hotspots (a building without heat, a loud bar) peak around 40-120/day; one Bronx
#      source submitted 400-3,900 "Noise - Residential" requests a day in January 2025.
#   2. Every day on which a bulk source exceeds 20 requests is flagged. 20 is just above the
#      99.9th percentile for ordinary location-days, and catches the source's quieter days
#      (80-350/day) that a single 200/day cut-off would let through.
BULK_SOURCE_DAILY_THRESHOLD = 200
BULK_SOURCE_ACTIVE_DAY_THRESHOLD = 20
BULK_GRID_DECIMALS = 3

# Anything open longer than two years is almost always a stale ticket closed in a bulk sweep.
MAX_PLAUSIBLE_RESOLUTION_DAYS = 730

TREATMENTS = {
    "Duplicate unique_key": "Dropped (kept latest record)",
    "Distinct complaint_type values": "Merged case variants (PLUMBING = Plumbing); grouped into business categories",
    "Distinct location_type values": "Merged case variants, fixed typos; grouped into location groups",
    "Borough 'Unspecified' or missing": "Inferred from ZIP where possible, else 'Unknown'",
    "ZIP missing or not an NYC ZIP": "Out-of-state / malformed ZIPs set to null",
    "Closed before created": "closed_at set to null; flagged is_closed_before_created",
    "Closed within 60s of creation": "Kept; flagged is_auto_closed; excluded from resolution time",
    "Status 'Closed' but no closed_date": "Treated as not closed (is_closed = False); flagged",
    "Open status but has closed_date": "Treated as not closed (is_closed = False); flagged",
    "Lat/long missing or outside NYC": "Out-of-bounds coordinates set to null",
}

CATEGORICAL_COLUMNS = [
    "agency",
    "agency_name",
    "complaint_type",
    "complaint_category",
    "descriptor",
    "location_type",
    "location_group",
    "status",
    "channel",
    "borough",
    "incident_zip",
    "community_board",
    "police_precinct",
    "resolution_bucket",
]


def to_field_names(frame: pd.DataFrame) -> pd.DataFrame:
    """Convert a portal CSV export to the dataset's field names and ISO timestamps; other input passes through."""
    if "Unique Key" not in frame.columns:
        return frame
    frame = frame.rename(columns=lambda header: re.sub(r"[^0-9a-z]+", "_", header.lower()).strip("_"))
    for name in TIMESTAMP_COLUMNS:
        if name in frame.columns:
            parsed = pd.to_datetime(frame[name], format=PORTAL_TIMESTAMP_FORMAT)
            frame[name] = parsed.dt.strftime("%Y-%m-%dT%H:%M:%S.000")
    return frame


def load_raw(raw_dir: Path) -> pd.DataFrame:
    files = sorted(raw_dir.glob("*.csv"))
    if not files:
        raise FileNotFoundError(
            f"No raw CSVs in {raw_dir}. Export the 2025 rows from NYC Open Data as CSV into this folder."
        )
    frames = [to_field_names(pd.read_csv(path, dtype=str, keep_default_na=True)) for path in files]
    print(f"Loaded {len(files)} raw file(s)")
    return pd.concat(frames, ignore_index=True)


def profile(df: pd.DataFrame, created: pd.Series, closed: pd.Series) -> dict:
    """Data-quality numbers computed the same way before and after cleaning."""
    duration = (closed - created).dt.total_seconds()
    zip_codes = df["incident_zip"].astype("string")
    return {
        "Rows": len(df),
        "Duplicate unique_key": int(df["unique_key"].duplicated().sum()),
        "Distinct complaint_type values": int(df["complaint_type"].nunique()),
        "Distinct location_type values": int(df["location_type"].nunique()),
        "Borough 'Unspecified' or missing": int((~df["borough"].isin(BOROUGHS)).sum()),
        "ZIP missing or not an NYC ZIP": int((~zip_codes.fillna("").str.match(NYC_ZIP_PATTERN)).sum()),
        "Closed before created": int((duration < 0).sum()),
        "Closed within 60s of creation": int(duration.between(0, AUTO_CLOSE_THRESHOLD_SECONDS).sum()),
        "Status 'Closed' but no closed_date": int(((df["status"] == "Closed") & closed.isna()).sum()),
        "Open status but has closed_date": int(((df["status"] != "Closed") & closed.notna()).sum()),
        "Lat/long missing or outside NYC": int((~in_nyc_bounds(df["latitude"], df["longitude"])).sum()),
    }


def in_nyc_bounds(latitude: pd.Series, longitude: pd.Series) -> pd.Series:
    lat = pd.to_numeric(latitude, errors="coerce")
    lon = pd.to_numeric(longitude, errors="coerce")
    return lat.between(*NYC_LATITUDE_RANGE) & lon.between(*NYC_LONGITUDE_RANGE)


def normalize_text(series: pd.Series) -> pd.Series:
    """Collapse whitespace and fix SHOUTING-CASE so 'PLUMBING' and 'Plumbing' become one value."""
    cleaned = series.astype("string").str.strip().str.replace(r"\s+", " ", regex=True)
    is_all_caps = cleaned.str.upper() == cleaned
    return cleaned.where(~is_all_caps, cleaned.str.title())


def clean_zip(series: pd.Series) -> pd.Series:
    five_digits = series.astype("string").str.strip().str.extract(r"^(\d{5})", expand=False)
    return five_digits.where(five_digits.fillna("").str.match(NYC_ZIP_PATTERN))


def infer_borough_from_zip(df: pd.DataFrame) -> pd.Series:
    """Fill unknown boroughs using the borough most often reported for the same ZIP in this dataset."""
    known = df[df["borough"].isin(BOROUGHS) & df["incident_zip"].notna()]
    zip_to_borough = known.groupby("incident_zip", observed=True)["borough"].agg(lambda s: s.mode().iat[0])
    inferred = df["incident_zip"].map(zip_to_borough)
    return df["borough"].where(df["borough"].isin(BOROUGHS), inferred)


def clean_community_board(series: pd.Series) -> pd.Series:
    parts = series.astype("string").str.extract(r"^(?P<number>\d+)\s+(?P<borough>[A-Z ]+)$")
    number = pd.to_numeric(parts["number"], errors="coerce")
    is_real_board = number.between(1, MAX_REAL_COMMUNITY_BOARD)
    label = parts["borough"].str.title() + " CB " + number.astype("Int64").astype("string").str.zfill(2)
    return label.where(is_real_board)


def map_location_group(location_type: pd.Series) -> pd.Series:
    lowered = location_type.str.lower()
    group = pd.Series(pd.NA, index=location_type.index, dtype="string")
    for keyword, group_name in LOCATION_GROUP_RULES:
        matches = group.isna() & lowered.str.contains(keyword, regex=False, na=False)
        group = group.mask(matches, group_name)
    return group.fillna("Other / Unknown")


def flag_bulk_submissions(df: pd.DataFrame) -> pd.Series:
    """Flag automated/serial submissions: see BULK_SOURCE_* constants for the two-stage rule."""
    source = pd.DataFrame(
        {
            "lat": df["latitude"].round(BULK_GRID_DECIMALS),
            "lon": df["longitude"].round(BULK_GRID_DECIMALS),
            "complaint_type": df["complaint_type"].astype("string"),
            "day": df["created_at"].dt.date,
        },
        index=df.index,
    )
    source_keys = ["lat", "lon", "complaint_type"]
    daily_count = source.groupby([*source_keys, "day"], dropna=False)["day"].transform("size")
    peak_daily_count = daily_count.groupby([source[k] for k in source_keys], dropna=False).transform("max")

    is_bulk_source = peak_daily_count > BULK_SOURCE_DAILY_THRESHOLD
    is_active_day = daily_count > BULK_SOURCE_ACTIVE_DAY_THRESHOLD
    return is_bulk_source & is_active_day & df["latitude"].notna()


def bucket_resolution(hours: pd.Series) -> pd.Series:
    edges = [0, 1, 24, 72, 24 * 7, 24 * 30, float("inf")]
    labels = ["< 1 hour", "1-24 hours", "1-3 days", "3-7 days", "7-30 days", "30+ days"]
    return pd.cut(hours, bins=edges, labels=labels, right=False).astype("string")


def clean(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict, dict]:
    raw_created = pd.to_datetime(raw["created_date"], errors="coerce")
    raw_closed = pd.to_datetime(raw["closed_date"], errors="coerce")
    before = profile(raw, raw_created, raw_closed)

    df = raw.drop_duplicates(subset="unique_key", keep="last").copy()
    df["created_at"] = pd.to_datetime(df["created_date"], errors="coerce")
    df["closed_at"] = pd.to_datetime(df["closed_date"], errors="coerce")
    df = df[df["created_at"].notna()]

    df["complaint_type"] = normalize_text(df["complaint_type"])
    df["descriptor"] = normalize_text(df["descriptor"]).fillna("Not Specified")
    df["location_type"] = (
        normalize_text(df["location_type"]).str.replace("Comercial", "Commercial", regex=False).fillna("Not Specified")
    )
    df["agency_name"] = df["agency_name"].astype("string").str.strip()
    df["status"] = df["status"].astype("string").str.strip().str.title()
    df["channel"] = df["open_data_channel_type"].astype("string").str.strip().str.title()

    category_by_type = {name: categorize_complaint_type(name) for name in df["complaint_type"].dropna().unique()}
    df["complaint_category"] = df["complaint_type"].map(category_by_type).fillna("Other")
    uncategorized = sorted(name for name, category in category_by_type.items() if category == "Other")
    if uncategorized:
        print(f"Complaint types mapped to 'Other' ({len(uncategorized)}): {uncategorized}")
    df["location_group"] = map_location_group(df["location_type"])

    df["incident_zip"] = clean_zip(df["incident_zip"])
    df["borough"] = df["borough"].astype("string").str.strip().str.upper()
    df["borough_was_inferred"] = ~df["borough"].isin(BOROUGHS) & df["incident_zip"].notna()
    df["borough"] = infer_borough_from_zip(df)
    df["borough_was_inferred"] &= df["borough"].notna()
    df["borough"] = df["borough"].str.title().fillna("Unknown")

    df["community_board"] = clean_community_board(df["community_board"])
    df["council_district"] = pd.to_numeric(df["council_district"], errors="coerce").astype("Int64")
    df["police_precinct"] = df["police_precinct"].astype("string").str.replace("Precinct ", "", regex=False)
    df["police_precinct"] = df["police_precinct"].where(df["police_precinct"].str.fullmatch(r"\d+"))

    has_valid_point = in_nyc_bounds(df["latitude"], df["longitude"])
    df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce").where(has_valid_point).round(6)
    df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce").where(has_valid_point).round(6)

    df["is_bulk_submission"] = flag_bulk_submissions(df)

    duration_seconds = (df["closed_at"] - df["created_at"]).dt.total_seconds()
    df["is_closed_before_created"] = duration_seconds < 0
    df["is_auto_closed"] = duration_seconds.between(0, AUTO_CLOSE_THRESHOLD_SECONDS)
    df["is_stale_closure"] = duration_seconds > MAX_PLAUSIBLE_RESOLUTION_DAYS * 86_400
    df.loc[df["is_closed_before_created"], "closed_at"] = pd.NaT

    # A request only counts as resolved when the status says so AND there is a usable timestamp;
    # either signal alone contradicts the other in a small share of rows.
    df["is_closed"] = (df["status"] == "Closed") & df["closed_at"].notna()
    df["is_status_inconsistent"] = (df["status"] == "Closed") != df["closed_at"].notna()

    resolution_hours = (df["closed_at"] - df["created_at"]).dt.total_seconds() / 3600
    is_measurable = df["is_closed"] & ~df["is_auto_closed"] & ~df["is_stale_closure"] & ~df["is_bulk_submission"]
    df["resolution_hours"] = resolution_hours.where(is_measurable).round(2)
    df["resolution_bucket"] = bucket_resolution(df["resolution_hours"]).fillna("Not measurable")

    df["created_hour"] = df["created_at"].dt.hour
    # A handful of agencies log date-only timestamps (exactly midnight); they would fake a spike at
    # 00:00 in any hour-of-day chart, so the hour is blanked for them.
    is_date_only = df["created_at"].dt.strftime("%H:%M:%S") == "00:00:00"
    df["created_hour"] = df["created_hour"].where(~is_date_only).astype("Int64")

    keep = [
        "unique_key", "created_at", "closed_at", "created_hour",
        "agency", "agency_name", "complaint_category", "complaint_type", "descriptor",
        "location_group", "location_type", "status", "channel",
        "borough", "borough_was_inferred", "incident_zip", "community_board",
        "council_district", "police_precinct", "latitude", "longitude",
        "is_closed", "resolution_hours", "resolution_bucket",
        "is_bulk_submission", "is_auto_closed", "is_closed_before_created",
        "is_stale_closure", "is_status_inconsistent",
    ]  # fmt: skip
    df = df[keep].sort_values("created_at").reset_index(drop=True)
    for column in CATEGORICAL_COLUMNS:
        df[column] = df[column].astype("category")

    after = profile(
        df.assign(incident_zip=df["incident_zip"].astype("string"), borough=df["borough"].astype("string").str.upper()),
        df["created_at"],
        df["closed_at"],
    )
    after["Distinct location groups"] = int(df["location_group"].nunique())
    after["Distinct complaint categories"] = int(df["complaint_category"].nunique())
    after["Rows flagged as bulk submissions"] = int(df["is_bulk_submission"].sum())
    after["Rows kept for resolution-time metrics"] = int(df["resolution_hours"].notna().sum())
    return df, before, after


def write_quality_report(before: dict, after: dict, path: Path) -> None:
    lines = [
        "# Data Quality Report",
        "",
        "Generated by `scripts/clean_311.py`. See `docs/cleaning_log.md` for the reasoning behind each rule.",
        "",
        "Rows with problems are flagged rather than deleted wherever the request itself is real, so",
        "the Clean column can still show a count; the Treatment column says how each one is handled.",
        "",
        "| Check | Raw | Clean | Treatment |",
        "|---|---:|---:|---|",
    ]
    for check in dict.fromkeys([*before, *after]):
        raw_value = f"{before[check]:,}" if check in before else "-"
        clean_value = f"{after[check]:,}" if check in after else "-"
        lines.append(f"| {check} | {raw_value} | {clean_value} | {TREATMENTS.get(check, '')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw-dir", default="data/raw", type=Path)
    parser.add_argument("--out", default="data/processed/service_requests_clean.parquet", type=Path)
    parser.add_argument("--report", default="docs/data_quality_report.md", type=Path)
    args = parser.parse_args()

    clean_df, before, after = clean(load_raw(args.raw_dir))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    clean_df.to_parquet(args.out, index=False)
    write_quality_report(before, after, args.report)

    print(f"Wrote {len(clean_df):,} rows to {args.out}")
    for check in before:
        print(f"  {check:<40} {before[check]:>12,} -> {after.get(check, 0):>12,}")


if __name__ == "__main__":
    main()
