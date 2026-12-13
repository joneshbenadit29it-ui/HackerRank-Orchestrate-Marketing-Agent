
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"

DATABASES = {
    "scopes": ("case_scopes.sqlite", "case_scopes"),
    "ads": ("ads.sqlite", "ads"),
    "delivery": ("delivery_report.sqlite", "delivery_report"),
    "outcomes": ("outcome_reports.sqlite", "outcome_reports"),
    "secondary": ("secondary_reports.sqlite", "secondary_reports"),
}

def load_table(key):
    filename, table = DATABASES[key]

    with sqlite3.connect(str(DATASET / filename)) as conn:
        return pd.read_sql_query(f'SELECT * FROM "{table}"', conn)

def show(title, df, columns=None):
    print("\n" + "=" * 75)
    print(title)
    print("=" * 75)

    if df.empty:
        print("NO MATCHING RECORDS")
        return

    if columns:
        columns = [c for c in columns if c in df.columns]
        print(df[columns].to_string(index=False))
    else:
        print(df.to_string(index=False))

def main():
    requests = pd.read_csv(DATASET / "marketing_requests.csv")

    scopes = load_table("scopes")
    delivery = load_table("delivery")
    outcomes = load_table("outcomes")
    secondary = load_table("secondary")

    for case_id in ["case_36", "case_58"]:
        request_rows = requests[
            requests["case_id"].astype(str) == case_id
        ]

        if request_rows.empty:
            print(f"Request not found: {case_id}")
            continue

        request = request_rows.iloc[0]
        cutoff = pd.Timestamp(request["as_of"])

        print("\n\n" + "#" * 75)
        print(f"CASE: {case_id}")
        print(f"Campaign: {request['campaign_id']}")
        print(f"as_of: {request['as_of']}")
        print(f"Deadline: {request['decision_deadline']}")
        print("#" * 75)

        case_scopes = scopes[
            scopes["case_id"].astype(str) == case_id
        ]

        scope_ids = set(
            case_scopes["scope_id"].dropna().astype(str)
        )

        show(
            f"{case_id} - SCOPES",
            case_scopes
        )

        ads = load_table("ads")
        campaign_ads = ads[
            ads["campaign_id"].astype(str)
            == str(request["campaign_id"])
        ]

        ad_ids = set(
            campaign_ads["ad_id"].dropna().astype(str)
        )

        matching_delivery = delivery[
            delivery["scope_id"].astype(str).isin(scope_ids)
            & delivery["ad_id"].astype(str).isin(ad_ids)
        ].copy()

        matching_delivery["delivery_date_parsed"] = pd.to_datetime(
            matching_delivery["delivery_date"],
            errors="coerce"
        )

        case_delivery = matching_delivery[
            matching_delivery["delivery_date_parsed"].notna()
            & (
                matching_delivery["delivery_date_parsed"].dt.normalize()
                <= cutoff
            )
        ].copy()

        show(
            f"{case_id} - MATCHING HISTORICAL DELIVERIES",
            case_delivery,
            [
                "delivery_id", "scope_id", "ad_id",
                "delivery_date", "spend_usd",
                "impressions", "clicks"
            ]
        )

        delivery_ids = set(
            case_delivery["delivery_id"].dropna().astype(str)
        )

        case_outcomes = outcomes[
            outcomes["delivery_id"].astype(str).isin(delivery_ids)
        ].copy()

        show(
            f"{case_id} - ALL MATCHING OUTCOME REPORTS",
            case_outcomes
        )

        case_secondary = secondary[
            secondary["delivery_id"].astype(str).isin(delivery_ids)
        ].copy()

        show(
            f"{case_id} - ALL MATCHING SECONDARY REPORTS",
            case_secondary
        )

        for title, frame in [
            ("OUTCOME", case_outcomes),
            ("SECONDARY", case_secondary)
        ]:
            if "reported_on" in frame.columns:
                dates = pd.to_datetime(
                    frame["reported_on"], errors="coerce"
                )
                known = dates.notna() & (dates.dt.normalize() <= cutoff)

                print(
                    f"\n{case_id} {title} report date summary:"
                )
                print(f"Total matching reports: {len(frame)}")
                print(f"Known by as_of: {int(known.sum())}")
                print(f"After as_of or undated: {int((~known).sum())}")

            if "settles_on" in frame.columns:
                settlements = pd.to_datetime(
                    frame["settles_on"], errors="coerce"
                )
                settled = (
                    settlements.notna()
                    & (settlements.dt.normalize() <= cutoff)
                )
                pending = (
                    settlements.notna()
                    & (settlements.dt.normalize() > cutoff)
                )

                print(f"Settled by as_of: {int(settled.sum())}")
                print(f"Settles after as_of: {int(pending.sum())}")

if __name__ == "__main__":
    main()
