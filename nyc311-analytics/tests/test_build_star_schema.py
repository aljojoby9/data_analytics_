import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from build_star_schema import build_model  # noqa: E402
from clean_311 import clean  # noqa: E402
from test_clean_311 import make_raw  # noqa: E402


def build_from(raw: pd.DataFrame) -> dict[str, pd.DataFrame]:
    cleaned, _, _ = clean(raw)
    return build_model(cleaned)


def test_agency_names_stay_attached_to_their_codes():
    raw = make_raw(
        agency=["NYPD", "DOB", "HPD"],
        agency_name=["New York City Police Department", "Department of Buildings", "Department of Housing"],
    )
    dim_agency = build_from(raw)["dim_agency"]
    names = dict(zip(dim_agency["agency"], dim_agency["agency_name"], strict=True))
    assert names == {
        "DOB": "Department of Buildings",
        "HPD": "Department of Housing",
        "NYPD": "New York City Police Department",
    }


def test_every_fact_row_resolves_to_its_original_attributes():
    raw = make_raw(
        complaint_type=["HEAT/HOT WATER", "Noise - Residential", "Illegal Parking"],
        borough=["BROOKLYN", "BRONX", "QUEENS"],
        incident_zip=["11201", "10466", "11368"],
        open_data_channel_type=["PHONE", "MOBILE", "ONLINE"],
    )
    tables = build_from(raw)
    fact = tables["fact_service_requests"]
    joined = fact.merge(tables["dim_complaint"], on="complaint_key").merge(tables["dim_location"], on="location_key")
    joined = joined.merge(tables["dim_channel"], on="channel_key").sort_values("unique_key")

    assert len(joined) == len(fact) == 3
    assert joined["complaint_type"].astype(str).tolist() == ["Heat/Hot Water", "Noise - Residential", "Illegal Parking"]
    assert joined["borough"].astype(str).tolist() == ["Brooklyn", "Bronx", "Queens"]
    assert joined["channel"].astype(str).tolist() == ["Phone", "Mobile", "Online"]


def test_date_dimension_covers_created_and_closed_dates():
    raw = make_raw(created_date=["2025-03-01T10:00:00.000"], closed_date=["2025-04-15T09:00:00.000"])
    tables = build_from(raw)
    date_keys = set(tables["dim_date"]["date_key"])
    fact = tables["fact_service_requests"]
    assert fact["created_date_key"].iloc[0] in date_keys
    assert fact["closed_date_key"].iloc[0] in date_keys
