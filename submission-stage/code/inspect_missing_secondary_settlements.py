
import sqlite3
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "dataset" / "secondary_reports.sqlite"
OUT = ROOT / "results" / "missing_secondary_settlements_audit.csv"

con = sqlite3.connect(DB)

tables = pd.read_sql_query(
    "SELECT name FROM sqlite_master WHERE type='table'",
    con
)

print("=" * 85)
print("STEP 23 - MISSING SECONDARY SETTLEMENT AUDIT")
print("=" * 85)

print("\nDATABASE TABLES")
print(tables.to_string(index=False))

table_name = tables.iloc[0]["name"]
df = pd.read_sql_query(
    f'SELECT * FROM "{table_name}"',
    con
)

con.close()

required = ["numerator", "denominator", "reported_on", "settles_on"]

missing_columns = [c for c in required if c not in df.columns]
if missing_columns:
    print("\nMissing expected columns:", missing_columns)
    print("Available columns:", df.columns.tolist())
    raise SystemExit("Please share this output before continuing.")

df["numerator_num"] = pd.to_numeric(df["numerator"], errors="coerce")
df["denominator_num"] = pd.to_numeric(df["denominator"], errors="coerce")

invalid = df[
    df["numerator_num"].isna()
    | df["denominator_num"].isna()
    | (df["denominator_num"] <= 0)
    | (df["numerator_num"] < 0)
    | (df["numerator_num"] > df["denominator_num"])
].copy()

invalid["reported_date"] = pd.to_datetime(
    invalid["reported_on"], errors="coerce"
)
invalid["settlement_date"] = pd.to_datetime(
    invalid["settles_on"], errors="coerce"
)

invalid["settlement_status"] = "Settlement date missing"

invalid.loc[
    invalid["settlement_date"].notna()
    & invalid["reported_date"].notna()
    & (invalid["settlement_date"] > invalid["reported_date"]),
    "settlement_status"
] = "Settlement after report date"

invalid.loc[
    invalid["settlement_date"].notna()
    & invalid["reported_date"].notna()
    & (invalid["settlement_date"] <= invalid["reported_date"]),
    "settlement_status"
] = "Settlement on or before report date"

print("\nTOTAL INVALID REPORTS:", len(invalid))

print("\nSETTLEMENT STATUS COUNTS")
print(invalid["settlement_status"].value_counts(dropna=False).to_string())

print("\nINVALID REPORTS WITH SETTLEMENT INFORMATION")
columns = [
    c for c in [
        "report_id",
        "delivery_id",
        "metric",
        "reported_on",
        "settles_on",
        "numerator",
        "denominator",
        "window_days",
        "settlement_status"
    ] if c in invalid.columns
]

print(invalid[columns].to_string(index=False))

invalid.to_csv(OUT, index=False)

print("\nCSV saved to:")
print(OUT)

print("\nSTEP 23 AUDIT COMPLETE.")
