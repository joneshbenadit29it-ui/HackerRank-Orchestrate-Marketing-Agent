
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"


def load_table(database_file, table_name):
    path = DATASET / database_file

    with sqlite3.connect(path) as connection:
        return pd.read_sql_query(
            f'SELECT * FROM "{table_name}"',
            connection
        )


def main():
    print("=" * 85)
    print("STEP 21 - SECONDARY REPORTING WINDOW AUDIT")
    print("=" * 85)

    secondary = load_table(
        "secondary_reports.sqlite",
        "secondary_reports"
    )

    delivery = load_table(
        "delivery_report.sqlite",
        "delivery_report"
    )

    required_secondary = [
        "report_id",
        "delivery_id",
        "metric",
        "numerator",
        "denominator",
        "window_days",
        "reported_on",
    ]

    required_delivery = [
        "delivery_id",
        "delivery_date",
    ]

    secondary = secondary[
        [c for c in required_secondary if c in secondary.columns]
    ]

    delivery = delivery[
        [c for c in required_delivery if c in delivery.columns]
    ]

    merged = secondary.merge(
        delivery,
        on="delivery_id",
        how="left",
        indicator=True
    )

    merged["reported_on"] = pd.to_datetime(
        merged["reported_on"],
        errors="coerce"
    )

    merged["delivery_date"] = pd.to_datetime(
        merged["delivery_date"],
        errors="coerce"
    )

    merged["window_days"] = pd.to_numeric(
        merged["window_days"],
        errors="coerce"
    )

    merged["numerator"] = pd.to_numeric(
        merged["numerator"],
        errors="coerce"
    )

    merged["denominator"] = pd.to_numeric(
        merged["denominator"],
        errors="coerce"
    )

    merged["elapsed_days"] = (
        merged["reported_on"] - merged["delivery_date"]
    ).dt.days

    merged["window_complete"] = (
        merged["elapsed_days"].notna()
        & merged["window_days"].notna()
        & (merged["elapsed_days"] >= merged["window_days"])
    )

    merged["valid_values"] = (
        merged["numerator"].notna()
        & merged["denominator"].notna()
        & (merged["denominator"] > 0)
    )

    print("\nTOTAL REPORTS:", len(merged))
    print("Matched delivery records:", int((merged["_merge"] == "both").sum()))
    print("Missing delivery records:", int((merged["_merge"] != "both").sum()))

    print("\nWINDOW COMPLETION SUMMARY")
    print("-------------------------")
    print("Complete windows:", int(merged["window_complete"].sum()))
    print("Incomplete or unknown windows:", int((~merged["window_complete"]).sum()))

    print("\nVALUE VALIDATION SUMMARY")
    print("------------------------")
    print("Reports with valid numerator and denominator:",
          int(merged["valid_values"].sum()))
    print("Reports with missing/invalid values:",
          int((~merged["valid_values"]).sum()))

    print("\nCOMBINED EVIDENCE SUMMARY")
    print("------------------------")

    usable = merged[
        merged["window_complete"] & merged["valid_values"]
    ]

    print("Reports with completed windows and valid values:",
          len(usable))

    print("\nBY METRIC")
    print("---------")

    summary = merged.groupby("metric", dropna=False).agg(
        total_reports=("report_id", "size"),
        completed_windows=("window_complete", "sum"),
        valid_values=("valid_values", "sum"),
    )

    print(summary.to_string())

    print("\nEXAMPLES OF INCOMPLETE OR UNKNOWN WINDOWS")
    print("-----------------------------------------")

    incomplete = merged[~merged["window_complete"]]

    columns = [
        c for c in [
            "report_id",
            "delivery_id",
            "metric",
            "delivery_date",
            "reported_on",
            "elapsed_days",
            "window_days",
            "numerator",
            "denominator",
        ]
        if c in incomplete.columns
    ]

    if incomplete.empty:
        print("None.")
    else:
        print(incomplete[columns].head(30).to_string(index=False))

    print("\nEXAMPLES OF COMPLETED WINDOWS")
    print("-----------------------------")

    columns = [
        c for c in [
            "report_id",
            "delivery_id",
            "metric",
            "delivery_date",
            "reported_on",
            "elapsed_days",
            "window_days",
            "numerator",
            "denominator",
        ]
        if c in usable.columns
    ]

    if usable.empty:
        print("No reports passed both checks.")
    else:
        print(usable[columns].head(20).to_string(index=False))

    print("\nSTEP 21 AUDIT COMPLETE.")


if __name__ == "__main__":
    main()
