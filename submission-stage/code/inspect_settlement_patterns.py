
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"

DATABASES = {
    "outcomes": ("outcome_reports.sqlite", "outcome_reports"),
    "secondary": ("secondary_reports.sqlite", "secondary_reports"),
}


def load_table(database_file, table_name):
    path = DATASET / database_file

    with sqlite3.connect(path) as connection:
        return pd.read_sql_query(
            f'SELECT * FROM "{table_name}"',
            connection
        )


def inspect(name, df):
    print("\n" + "=" * 85)
    print(f"{name.upper()} SETTLEMENT AUDIT")
    print("=" * 85)

    print(f"Total reports: {len(df)}")

    if "settles_on" not in df.columns:
        print("No settles_on column found.")
        return

    missing = df["settles_on"].isna() | (
        df["settles_on"].astype(str).str.strip() == ""
    )

    print(f"Blank settlement dates: {int(missing.sum())}")
    print(f"Present settlement dates: {int((~missing).sum())}")

    if "reported_on" in df.columns:
        print("\nSettlement date availability by report date:")
        print(
            df.assign(settlement_missing=missing)
              .groupby(["reported_on", "settlement_missing"])
              .size()
              .to_string()
        )

    group_column = (
        "event" if "event" in df.columns
        else "metric" if "metric" in df.columns
        else None
    )

    if group_column:
        print(f"\nSettlement availability by {group_column}:")
        summary = (
            df.assign(settlement_missing=missing)
              .groupby(group_column)
              .agg(
                  total_reports=(group_column, "size"),
                  missing_settlement=("settlement_missing", "sum")
              )
              .reset_index()
        )
        print(summary.to_string(index=False))

    print("\nSample reports with blank settlement dates:")

    sample = df.loc[missing].copy()

    useful_columns = [
        column for column in [
            "report_id",
            "delivery_id",
            "event",
            "metric",
            "stage",
            "count",
            "numerator",
            "denominator",
            "window_days",
            "reported_on",
            "settles_on",
            "measurement_definition",
        ]
        if column in sample.columns
    ]

    if sample.empty:
        print("None.")
    else:
        print(sample[useful_columns].head(20).to_string(index=False))


def main():
    print("STEP 20 - FULL DATASET SETTLEMENT DATE AUDIT")

    for name, (database_file, table_name) in DATABASES.items():
        df = load_table(database_file, table_name)
        inspect(name, df)

    print("\nSTEP 20 AUDIT COMPLETE.")


if __name__ == "__main__":
    main()
