import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clean_311 import (  # noqa: E402
    BULK_SOURCE_ACTIVE_DAY_THRESHOLD,
    BULK_SOURCE_DAILY_THRESHOLD,
    clean,
    clean_community_board,
    clean_zip,
    normalize_text,
    to_field_names,
)
from complaint_categories import categorize_complaint_type  # noqa: E402


def make_raw(**overrides: list) -> pd.DataFrame:
    """One valid raw row per list element; override any column with a list of the same length."""
    length = len(next(iter(overrides.values()))) if overrides else 1
    base = {
        "unique_key": [str(1000 + i) for i in range(length)],
        "created_date": ["2025-03-01T10:00:00.000"] * length,
        "closed_date": ["2025-03-01T14:00:00.000"] * length,
        "due_date": [None] * length,
        "resolution_action_updated_date": [None] * length,
        "agency": ["HPD"] * length,
        "agency_name": ["Department of Housing Preservation and Development"] * length,
        "complaint_type": ["HEAT/HOT WATER"] * length,
        "descriptor": ["Entire Building"] * length,
        "location_type": ["RESIDENTIAL BUILDING"] * length,
        "status": ["Closed"] * length,
        "open_data_channel_type": ["PHONE"] * length,
        "borough": ["BROOKLYN"] * length,
        "city": ["BROOKLYN"] * length,
        "incident_zip": ["11201"] * length,
        "community_board": ["02 BROOKLYN"] * length,
        "council_district": ["33"] * length,
        "police_precinct": ["Precinct 84"] * length,
        "latitude": ["40.6955"] * length,
        "longitude": ["-73.9890"] * length,
    }
    base.update(overrides)
    return pd.DataFrame(base, dtype="string")


def test_normalize_text_merges_case_variants_but_keeps_mixed_case():
    result = normalize_text(pd.Series(["PLUMBING", "Plumbing", "  Noise -  Residential ", "BEST/Site Safety"]))
    assert result.tolist() == ["Plumbing", "Plumbing", "Noise - Residential", "BEST/Site Safety"]


def test_clean_zip_rejects_non_nyc_and_malformed_codes():
    result = clean_zip(pd.Series(["11201", "10001-1234", "07032", "21044", "N/A", None]))
    assert result.tolist()[:2] == ["11201", "10001"]
    assert result.iloc[2:].isna().all()


def test_clean_community_board_keeps_only_real_districts():
    result = clean_community_board(pd.Series(["12 BRONX", "02 STATEN ISLAND", "0 Unspecified", "81 QUEENS"]))
    assert result.tolist()[:2] == ["Bronx CB 12", "Staten Island CB 02"]
    assert result.iloc[2:].isna().all()


@pytest.mark.parametrize(
    ("complaint_type", "expected"),
    [
        ("Noise - Residential", "Noise"),
        ("Heat/Hot Water", "Housing & Buildings"),
        ("Water Leak", "Housing & Buildings"),
        ("Water System", "Water & Sewer"),
        ("Illegal Parking", "Parking & Vehicles"),
        ("Rodent", "Public Health & Environment"),
        ("Something Brand New", "Other"),
    ],
)
def test_categorize_complaint_type(complaint_type, expected):
    assert categorize_complaint_type(complaint_type) == expected


def test_closed_before_created_loses_close_date_and_is_not_measurable():
    df, _, _ = clean(make_raw(closed_date=["2025-02-26T10:00:00.000"]))
    row = df.iloc[0]
    assert row["is_closed_before_created"]
    assert pd.isna(row["closed_at"])
    assert not row["is_closed"]
    assert pd.isna(row["resolution_hours"])


def test_auto_closed_request_is_excluded_from_resolution_time():
    df, _, _ = clean(make_raw(closed_date=["2025-03-01T10:00:30.000"]))
    assert df.iloc[0]["is_auto_closed"]
    assert pd.isna(df.iloc[0]["resolution_hours"])


def test_normal_request_gets_resolution_hours_and_bucket():
    df, _, _ = clean(make_raw())
    assert df.iloc[0]["resolution_hours"] == 4.0
    assert df.iloc[0]["resolution_bucket"] == "1-24 hours"
    assert df.iloc[0]["complaint_type"] == "Heat/Hot Water"


def test_closed_status_without_close_date_is_not_closed():
    df, _, _ = clean(make_raw(closed_date=[None]))
    assert not df.iloc[0]["is_closed"]
    assert df.iloc[0]["is_status_inconsistent"]


def test_unspecified_borough_is_inferred_from_zip():
    df, _, _ = clean(make_raw(borough=["BROOKLYN", "BROOKLYN", "Unspecified"]))
    inferred = df[df["unique_key"] == "1002"].iloc[0]
    assert inferred["borough"] == "Brooklyn"
    assert inferred["borough_was_inferred"]


def test_duplicate_keys_are_dropped():
    df, before, _ = clean(make_raw(unique_key=["1", "1", "2"]))
    assert before["Duplicate unique_key"] == 1
    assert len(df) == 2


def test_bulk_detection_flags_source_peak_and_quiet_days_but_not_busy_buildings():
    peak_day = BULK_SOURCE_DAILY_THRESHOLD + 1
    quiet_day = BULK_SOURCE_ACTIVE_DAY_THRESHOLD + 5
    trickle_day = 3
    busy_building = BULK_SOURCE_DAILY_THRESHOLD - 50  # e.g. a building with no heat: busy, but real

    groups = [
        # (rows, created date, latitude, complaint type)
        (peak_day, "2025-03-01", "40.8919", "Noise - Residential"),
        (quiet_day, "2025-03-02", "40.8919", "Noise - Residential"),
        (trickle_day, "2025-03-03", "40.8919", "Noise - Residential"),
        (busy_building, "2025-03-01", "40.6500", "HEAT/HOT WATER"),
    ]
    columns = {"created_date": [], "closed_date": [], "latitude": [], "complaint_type": []}
    for rows, day, latitude, complaint_type in groups:
        columns["created_date"] += [f"{day}T10:00:00.000"] * rows
        columns["closed_date"] += [f"{day}T14:00:00.000"] * rows
        columns["latitude"] += [latitude] * rows
        columns["complaint_type"] += [complaint_type] * rows
    total = sum(rows for rows, *_ in groups)
    raw = make_raw(**columns, unique_key=[str(i) for i in range(total)], longitude=["-73.8602"] * total)

    df, _, _ = clean(raw)
    flagged_by_day = df[df["is_bulk_submission"]].groupby(df["created_at"].dt.day).size().to_dict()

    assert flagged_by_day == {1: peak_day, 2: quiet_day}
    assert not df.loc[df["latitude"] == 40.65, "is_bulk_submission"].any()
    assert df.loc[df["is_bulk_submission"], "resolution_hours"].isna().all()


def test_portal_export_is_converted_to_field_names_and_iso_timestamps():
    export = pd.DataFrame(
        {
            "Unique Key": ["1"],
            "Created Date": ["03/01/2025 10:15:00 PM"],
            "Closed Date": [None],
            "Incident Zip": ["10466"],
            "Open Data Channel Type": ["ONLINE"],
        }
    )

    converted = to_field_names(export)

    assert list(converted.columns) == [
        "unique_key", "created_date", "closed_date", "incident_zip", "open_data_channel_type"
    ]  # fmt: skip
    assert converted.loc[0, "created_date"] == "2025-03-01T22:15:00.000"
    assert pd.isna(converted.loc[0, "closed_date"])


def test_field_name_input_passes_through_unchanged():
    raw = make_raw()
    assert to_field_names(raw) is raw
