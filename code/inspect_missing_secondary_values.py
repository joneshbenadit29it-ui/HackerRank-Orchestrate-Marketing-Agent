
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"


def load_table(database_file, table_name):
    with sqlite3.connect(DATASET / database_file) as connection:
        return pd.read_sql_query(
            f'SELECT * FROM "{table_name}"',
            connection
        )


def main():
    print("=" * 85)
    print("STEP 22 - MISSING SECONDARY VALUE AUDIT")
    print("=" * 85)

    secondary = load_table(
        "secondary_reports.sqlite",
        "secondary_reports"
    )

    delivery = load_table(
        "delivery_report.sqlite",
        "delivery_report"
    )

    merged = secondary.merge(
        delivery[["delivery_id", "delivery_date"]],
        on="delivery_id",
        how="left",
        validate="many_to_one"
    )

    merged["numerator"] = pd.to_numeric(
        merged["numerator"], errors="coerce"
    )

    merged["denominator"] = pd.to_numeric(
        merged["denominator"], errors="coerce"
    )

    merged["window_days"] = pd.to_numeric(
        merged["window_days"], errors="coerce"
    )

    merged["delivery_date"] = pd.to_datetime(
        merged["delivery_date"], errors="coerce"
    )

    merged["reported_on"] = pd.to_datetime(
        merged["reported_on"], errors="coerce"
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
        & (merged["numerator"] >= 0)
        & (merged["denominator"] > 0)
        & (merged["numerator"] <= merged["denominator"])
    )

    invalid = merged[~merged["valid_values"]].copy()

    print(f"\nTotal secondary reports: {len(merged)}")
    print(f"Reports with missing/invalid values: {len(invalid)}")

    print("\nINVALID VALUE REASONS")
    print("-" * 85)

    invalid["reason"] = invalid.apply(
        lambda row: (
            "Missing numerator"
            if pd.isna(row["numerator"])
            else "Missing denominator"
            if pd.isna(row["denominator"])
            else "Negative numerator"
            if row["numerator"] < 0
            else "Non-positive denominator"
            if row["denominator"] <= 0
            else "Numerator exceeds denominator"
            if row["numerator"] > row["denominator"]
            else "Other invalid values"
        ),
        axis=1
    )

    print(invalid["reason"].value_counts().to_string())

    print("\nWINDOW COMPLETION OF INVALID REPORTS")
    print("-" * 85)
    print(
        invalid["window_complete"]
        .value_counts(dropna=False)
        .to_string()
    )

    print("\nINVALID REPORTS BY METRIC")
    print("-" * 85)

    print(
        invalid.groupby("metric")
        .size()
        .sort_values(ascending=False)
        .to_string()
    )

    columns = [
        "report_id",
        "delivery_id",
        "metric",
        "delivery_date",
        "reported_on",
        "elapsed_days",
        "window_days",
        "window_complete",
        "numerator",
        "denominator",
        "reason",
    ]

    print("\nALL INVALID REPORTS")
    print("-" * 85)
    print(
        invalid[columns]
        .sort_values(["metric", "reported_on"], na_position="last")
        .to_string(index=False)
    )

    output = ROOT / "results" / "missing_secondary_values_audit.csv"
    invalid[columns].to_csv(output, index=False)

    print("\nCSV report saved to:")
    print(output)

    print("\nSTEP 22 AUDIT COMPLETE.")


if __name__ == "__main__":
    main()
