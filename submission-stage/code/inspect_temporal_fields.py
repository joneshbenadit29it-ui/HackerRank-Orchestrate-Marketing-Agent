
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"

DATABASES = [
    "case_scopes.sqlite",
    "ads.sqlite",
    "ad_limits.sqlite",
    "delivery_report.sqlite",
    "outcome_reports.sqlite",
    "secondary_reports.sqlite",
    "ab_tests.sqlite",
    "video_segment_metrics.sqlite",
]

DATE_KEYWORDS = (
    "date", "time", "timestamp", "period", "window",
    "start", "end", "settle", "report", "created",
    "updated", "served", "delivered", "deadline",
    "as_of", "expiry", "expires"
)

STATUS_KEYWORDS = (
    "status", "state", "pending", "confirmed",
    "settled", "complete", "eligible"
)


def main():
    print("=" * 75)
    print("STEP 17 - TEMPORAL AND SETTLEMENT FIELD INSPECTION")
    print("=" * 75)

    for filename in DATABASES:
        path = DATASET / filename

        print(f"\n\nDATABASE: {filename}")
        print("-" * 75)

        if not path.exists():
            print("ERROR: Database file not found.")
            continue

        with sqlite3.connect(str(path)) as connection:
            tables = pd.read_sql_query(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' ORDER BY name",
                connection
            )

            for table_name in tables["name"]:
                print(f"\nTABLE: {table_name}")

                columns = pd.read_sql_query(
                    f'PRAGMA table_info("{table_name}")',
                    connection
                )

                names = columns["name"].astype(str).tolist()

                selected = [
                    name for name in names
                    if any(word in name.lower()
                           for word in DATE_KEYWORDS + STATUS_KEYWORDS)
                ]

                if not selected:
                    print("No obvious date/status columns found.")
                    continue

                print("Relevant columns:")

                for name in selected:
                    print(f"\n  COLUMN: {name}")

                    sample = pd.read_sql_query(
                        f'SELECT "{name}" FROM "{table_name}" '
                        f'WHERE "{name}" IS NOT NULL LIMIT 8',
                        connection
                    )

                    values = sample[name].tolist()
                    print(f"  Sample values: {values}")

    print("\n\n" + "=" * 75)
    print("REQUEST DATE AND DEADLINE SAMPLE")
    print("=" * 75)

    requests_path = DATASET / "marketing_requests.csv"

    if requests_path.exists():
        requests = pd.read_csv(requests_path)

        columns = [
            column for column in [
                "case_id", "as_of", "decision_deadline"
            ]
            if column in requests.columns
        ]

        print(requests[columns].head(15).to_string(index=False))
    else:
        print("Marketing requests CSV not found.")

    print("\nStep 17 inspection completed.")
    

if __name__ == "__main__":
    main()
