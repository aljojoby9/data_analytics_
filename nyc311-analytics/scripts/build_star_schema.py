"""Turn the cleaned 311 table into a star schema for Power BI and a SQLite database for SQL analysis.

Outputs (data/model/):
  fact_service_requests.csv   one row per service request, foreign keys + measures + quality flags
  dim_date.csv                calendar for created and closed dates (role-playing dimension)
  dim_complaint.csv           category > complaint type > descriptor hierarchy
  dim_agency.csv              agency code and name
  dim_location.csv            borough > community board / ZIP / council district / precinct
  dim_location_type.csv       location group > location type
  dim_channel.csv             how the request was submitted
  dim_borough.csv             borough population, for per-capita measures
  nyc311.db                   the same tables in SQLite

Usage:
    python scripts/build_star_schema.py
"""

import argparse
import sqlite3
from pathlib import Path

import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

# 2020 Decennial Census (U.S. Census Bureau), used for requests-per-1,000-residents measures.
BOROUGH_POPULATION_2020 = {
    "Bronx": 1_472_654,
    "Brooklyn": 2_736_074,
    "Manhattan": 1_694_251,
    "Queens": 2_405_464,
    "Staten Island": 495_747,
}

# NYC "heat season", during which landlords are legally required to provide heat.
HEAT_SEASON_MONTHS = {10, 11, 12, 1, 2, 3, 4, 5}

SEASON_BY_MONTH = {
    12: "Winter", 1: "Winter", 2: "Winter",
    3: "Spring", 4: "Spring", 5: "Spring",
    6: "Summer", 7: "Summer", 8: "Summer",
    9: "Fall", 10: "Fall", 11: "Fall",
}  # fmt: skip


def build_dimension(df: pd.DataFrame, columns: list[str], key_name: str) -> pd.DataFrame:
    """Distinct combinations of `columns` with a surrogate integer key, sorted for readability."""
    dimension = df[columns].drop_duplicates().sort_values(columns, na_position="last").reset_index(drop=True)
    dimension.insert(0, key_name, range(1, len(dimension) + 1))
    return dimension


def attach_key(df: pd.DataFrame, dimension: pd.DataFrame, columns: list[str], key_name: str) -> pd.Series:
    # Merge on string-typed copies so categorical/NA columns join reliably in both directions.
    left = df[columns].astype("string").fillna("<NA>")
    right = dimension[[key_name, *columns]].astype({c: "string" for c in columns}).fillna("<NA>")
    keys = left.merge(right, on=columns, how="left")[key_name]
    if keys.isna().any():
        raise ValueError(f"{key_name}: {keys.isna().sum()} fact rows did not match the dimension")
    return keys.astype("int64").set_axis(df.index)


def build_date_dimension(first_day: pd.Timestamp, last_day: pd.Timestamp) -> pd.DataFrame:
    dates = pd.date_range(first_day.normalize(), last_day.normalize(), freq="D")
    holidays = set(USFederalHolidayCalendar().holidays(start=dates.min(), end=dates.max()))
    return pd.DataFrame(
        {
            "date_key": dates.strftime("%Y%m%d").astype(int),
            "date": dates.date,
            "year": dates.year,
            "quarter": "Q" + dates.quarter.astype(str),
            "month_number": dates.month,
            "month_name": dates.strftime("%B"),
            "month_short": dates.strftime("%b"),
            "year_month": dates.strftime("%Y-%m"),
            "week_of_year": dates.isocalendar().week.to_numpy(),
            "day_of_month": dates.day,
            "weekday_number": dates.day_of_week + 1,
            "weekday_name": dates.strftime("%A"),
            "weekday_short": dates.strftime("%a"),
            "is_weekend": dates.day_of_week >= 5,
            "is_federal_holiday": dates.isin(holidays),
            "season": dates.month.map(SEASON_BY_MONTH),
            "is_heat_season": dates.month.isin(HEAT_SEASON_MONTHS),
        }
    )


def to_date_key(timestamps: pd.Series) -> pd.Series:
    return pd.to_numeric(timestamps.dt.strftime("%Y%m%d"), errors="coerce").astype("Int64")


def build_model(clean: pd.DataFrame) -> dict[str, pd.DataFrame]:
    complaint_columns = ["complaint_category", "complaint_type", "descriptor"]
    location_columns = ["borough", "community_board", "incident_zip", "council_district", "police_precinct"]
    location_type_columns = ["location_group", "location_type"]

    dim_complaint = build_dimension(clean, complaint_columns, "complaint_key")

    # Agency names occasionally vary for the same code; keep the most common spelling per code.
    # Cast to plain strings first: mapping one categorical through another misaligns the labels.
    agency_pairs = clean[["agency", "agency_name"]].astype("string")
    agency_names = agency_pairs.groupby("agency")["agency_name"].agg(lambda s: s.mode().iat[0])
    dim_agency = build_dimension(clean, ["agency"], "agency_key")
    dim_agency["agency"] = dim_agency["agency"].astype("string")
    dim_agency["agency_name"] = dim_agency["agency"].map(agency_names)

    dim_location = build_dimension(clean, location_columns, "location_key")
    dim_location_type = build_dimension(clean, location_type_columns, "location_type_key")
    dim_channel = build_dimension(clean, ["channel"], "channel_key")

    dim_borough = pd.DataFrame(
        {"borough": list(BOROUGH_POPULATION_2020), "population_2020": list(BOROUGH_POPULATION_2020.values())}
    )
    dim_borough = pd.concat([dim_borough, pd.DataFrame({"borough": ["Unknown"], "population_2020": [pd.NA]})])

    last_day = max(clean["created_at"].max(), clean["closed_at"].max())
    dim_date = build_date_dimension(clean["created_at"].min(), last_day)

    fact = pd.DataFrame(
        {
            "unique_key": clean["unique_key"],
            "created_date_key": to_date_key(clean["created_at"]),
            "created_hour": clean["created_hour"],
            "closed_date_key": to_date_key(clean["closed_at"]),
            "complaint_key": attach_key(clean, dim_complaint, complaint_columns, "complaint_key"),
            "agency_key": attach_key(clean, dim_agency, ["agency"], "agency_key"),
            "location_key": attach_key(clean, dim_location, location_columns, "location_key"),
            "location_type_key": attach_key(clean, dim_location_type, location_type_columns, "location_type_key"),
            "channel_key": attach_key(clean, dim_channel, ["channel"], "channel_key"),
            "status": clean["status"],
            "is_closed": clean["is_closed"].astype(bool),
            "resolution_hours": clean["resolution_hours"],
            "resolution_bucket": clean["resolution_bucket"],
            "latitude": clean["latitude"],
            "longitude": clean["longitude"],
            "is_bulk_submission": clean["is_bulk_submission"],
            "is_auto_closed": clean["is_auto_closed"],
            "is_closed_before_created": clean["is_closed_before_created"],
            "is_stale_closure": clean["is_stale_closure"],
            "is_status_inconsistent": clean["is_status_inconsistent"].astype(bool),
            "borough_was_inferred": clean["borough_was_inferred"],
        }
    )  # fmt: skip

    return {
        "fact_service_requests": fact,
        "dim_date": dim_date,
        "dim_complaint": dim_complaint,
        "dim_agency": dim_agency,
        "dim_location": dim_location,
        "dim_location_type": dim_location_type,
        "dim_channel": dim_channel,
        "dim_borough": dim_borough,
    }


def write_sqlite(tables: dict[str, pd.DataFrame], db_path: Path) -> None:
    db_path.unlink(missing_ok=True)
    with sqlite3.connect(db_path) as connection:
        for name, table in tables.items():
            sqlite_ready = table.copy()
            for column in sqlite_ready.columns:
                if isinstance(sqlite_ready[column].dtype, pd.CategoricalDtype):
                    sqlite_ready[column] = sqlite_ready[column].astype("string")
            sqlite_ready.to_sql(name, connection, index=False, chunksize=100_000)
        connection.executescript(
            """
            CREATE INDEX ix_fact_created ON fact_service_requests (created_date_key);
            CREATE INDEX ix_fact_complaint ON fact_service_requests (complaint_key);
            CREATE INDEX ix_fact_agency ON fact_service_requests (agency_key);
            CREATE INDEX ix_fact_location ON fact_service_requests (location_key);
            """
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clean", default="data/processed/service_requests_clean.parquet", type=Path)
    parser.add_argument("--out-dir", default="data/model", type=Path)
    args = parser.parse_args()

    tables = build_model(pd.read_parquet(args.clean))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(args.out_dir / f"{name}.csv", index=False)
        print(f"{name:<24} {len(table):>10,} rows")
    write_sqlite(tables, args.out_dir / "nyc311.db")
    print(f"SQLite database written to {args.out_dir / 'nyc311.db'}")


if __name__ == "__main__":
    main()
