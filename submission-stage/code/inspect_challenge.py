
import csv
import json
import sqlite3
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone


# ============================================================
# PROJECT PATHS
# ============================================================

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"
CODE_DIR = ROOT / "code"

RESULTS_DIR = ROOT / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

PROBLEM_FILE = ROOT / "problem_statement.md"

INVENTORY_JSON = RESULTS_DIR / "challenge_inventory.json"
INVENTORY_TEXT = RESULTS_DIR / "challenge_inventory.txt"


# ============================================================
# GENERAL HELPERS
# ============================================================

def relative_path(path):
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def get_file_size(path):
    try:
        return path.stat().st_size
    except OSError:
        return None


# ============================================================
# CSV INSPECTION
# ============================================================

def inspect_csv(path):

    result = {
        "file": relative_path(path),
        "type": "CSV",
        "readable": False,
        "rows": None,
        "columns": [],
        "sample_rows": [],
        "error": None,
    }

    try:
        with open(
            path,
            "r",
            encoding="utf-8-sig",
            newline=""
        ) as file:

            reader = csv.DictReader(file)

            result["columns"] = reader.fieldnames or []

            row_count = 0

            for row in reader:
                row_count += 1

                # Keep only the first three sample rows.
                if len(result["sample_rows"]) < 3:
                    result["sample_rows"].append(row)

            result["rows"] = row_count
            result["readable"] = True

    except Exception as error:
        result["error"] = str(error)

    return result


# ============================================================
# SQLITE DATABASE INSPECTION
# ============================================================

def inspect_sqlite(path):

    result = {
        "file": relative_path(path),
        "type": "SQLite",
        "readable": False,
        "tables": [],
        "error": None,
    }

    connection = None

    try:
        # Open in read-only mode so the original database
        # cannot be accidentally modified.
        uri = path.resolve().as_uri() + "?mode=ro"

        connection = sqlite3.connect(
            uri,
            uri=True
        )

        connection.row_factory = sqlite3.Row

        table_rows = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            ORDER BY name
            """
        ).fetchall()

        for table_row in table_rows:

            table_name = table_row["name"]

            # Escape quotes in table names.
            safe_name = table_name.replace('"', '""')

            schema_rows = connection.execute(
                f'PRAGMA table_info("{safe_name}")'
            ).fetchall()

            columns = []

            for column in schema_rows:
                columns.append({
                    "name": column["name"],
                    "type": column["type"],
                    "not_null": bool(column["notnull"]),
                    "primary_key": bool(column["pk"]),
                })

            count_result = connection.execute(
                f'SELECT COUNT(*) FROM "{safe_name}"'
            ).fetchone()

            result["tables"].append({
                "table_name": table_name,
                "row_count": count_result[0],
                "columns": columns,
            })

        result["readable"] = True

    except Exception as error:
        result["error"] = str(error)

    finally:
        if connection is not None:
            connection.close()

    return result


# ============================================================
# MEDIA FILE INSPECTION
# ============================================================

def inspect_media():

    media_dir = DATASET / "media"

    result = {
        "directory": relative_path(media_dir),
        "exists": media_dir.exists(),
        "total_files": 0,
        "extensions": {},
        "files": [],
    }

    if not media_dir.exists():
        return result

    extension_counts = Counter()

    for path in media_dir.rglob("*"):

        if not path.is_file():
            continue

        result["total_files"] += 1

        extension = path.suffix.lower() or "[no extension]"

        extension_counts[extension] += 1

        result["files"].append({
            "file": relative_path(path),
            "size_bytes": get_file_size(path),
            "extension": extension,
        })

    result["extensions"] = dict(extension_counts)

    return result


# ============================================================
# PROBLEM STATEMENT INSPECTION
# ============================================================

def inspect_problem_statement():

    result = {
        "file": relative_path(PROBLEM_FILE),
        "exists": PROBLEM_FILE.exists(),
        "readable": False,
        "line_count": 0,
        "headings": [],
        "important_lines": [],
        "error": None,
    }

    if not PROBLEM_FILE.exists():
        result["error"] = "problem_statement.md was not found."
        return result

    try:
        content = PROBLEM_FILE.read_text(
            encoding="utf-8"
        )

        lines = content.splitlines()

        result["line_count"] = len(lines)
        result["readable"] = True

        for line in lines:

            stripped = line.strip()

            if stripped.startswith("#"):
                result["headings"].append(stripped)

            lowered = stripped.lower()

            keywords = [
                "required output",
                "output.csv",
                "evaluation",
                "secondary metric",
                "as_of",
                "case_id",
                "campaign_id",
                "budget",
                "evidence",
                "comparison",
            ]

            if any(keyword in lowered for keyword in keywords):
                result["important_lines"].append(stripped)

    except Exception as error:
        result["error"] = str(error)

    return result


# ============================================================
# OUTPUT TEMPLATE INSPECTION
# ============================================================

def inspect_output_template():

    possible_paths = [
        DATASET / "output.csv",
        ROOT / "output.csv",
    ]

    for path in possible_paths:

        if not path.exists():
            continue

        result = inspect_csv(path)

        result["purpose"] = "Official output template"

        return result

    return {
        "file": None,
        "found": False,
        "message": "No output.csv template found in expected locations."
    }


# ============================================================
# COMPLETE CHALLENGE INVENTORY
# ============================================================

def build_inventory():

    inventory = {
        "project": "HackerRank Orchestrate December 2026",
        "challenge": "Are the Campaigns Working?",
        "generated_at_utc": datetime.now(
            timezone.utc
        ).isoformat(),

        "project_root": str(ROOT),

        "dataset_directory_exists": DATASET.exists(),

        "csv_files": [],
        "sqlite_databases": [],
        "media": {},
        "problem_statement": {},
        "output_template": {},
        "other_files": [],

        "summary": {},
    }

    if not DATASET.exists():
        raise FileNotFoundError(
            f"Dataset directory not found: {DATASET}"
        )

    # --------------------------------------------------------
    # Inspect all CSV files under dataset/
    # --------------------------------------------------------

    for path in sorted(DATASET.rglob("*.csv")):

        inventory["csv_files"].append(
            inspect_csv(path)
        )

    # --------------------------------------------------------
    # Inspect all SQLite database files under dataset/
    # --------------------------------------------------------

    database_paths = sorted(
        list(DATASET.rglob("*.sqlite"))
        + list(DATASET.rglob("*.sqlite3"))
        + list(DATASET.rglob("*.db"))
    )

    for path in database_paths:

        inventory["sqlite_databases"].append(
            inspect_sqlite(path)
        )

    # --------------------------------------------------------
    # Inspect creative media
    # --------------------------------------------------------

    inventory["media"] = inspect_media()

    # --------------------------------------------------------
    # Inspect challenge instructions
    # --------------------------------------------------------

    inventory["problem_statement"] = (
        inspect_problem_statement()
    )

    # --------------------------------------------------------
    # Inspect official output template
    # --------------------------------------------------------

    inventory["output_template"] = (
        inspect_output_template()
    )

    # --------------------------------------------------------
    # Find other dataset files
    # --------------------------------------------------------

    known_files = {
        Path(item["file"])
        for item in (
            inventory["csv_files"]
            + inventory["sqlite_databases"]
        )
    }

    for path in sorted(DATASET.rglob("*")):

        if not path.is_file():
            continue

        if path.suffix.lower() in [
            ".csv",
            ".sqlite",
            ".sqlite3",
            ".db",
        ]:
            continue

        inventory["other_files"].append({
            "file": relative_path(path),
            "size_bytes": get_file_size(path),
            "extension": path.suffix.lower(),
        })

    # --------------------------------------------------------
    # Summary
    # --------------------------------------------------------

    total_csv_rows = sum(
        item["rows"] or 0
        for item in inventory["csv_files"]
        if item["readable"]
    )

    total_tables = sum(
        len(database["tables"])
        for database in inventory["sqlite_databases"]
        if database["readable"]
    )

    inventory["summary"] = {
        "csv_file_count": len(inventory["csv_files"]),
        "sqlite_database_count": len(
            inventory["sqlite_databases"]
        ),
        "sqlite_table_count": total_tables,
        "total_csv_rows_across_files": total_csv_rows,
        "media_file_count": inventory["media"]["total_files"],
        "other_file_count": len(inventory["other_files"]),
        "problem_statement_readable": (
            inventory["problem_statement"]["readable"]
        ),
    }

    return inventory


# ============================================================
# SAVE REPORTS
# ============================================================

def save_reports(inventory):

    with open(
        INVENTORY_JSON,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            inventory,
            file,
            indent=4,
            ensure_ascii=False
        )

    lines = []

    lines.append("=" * 65)
    lines.append("HACKERRANK ORCHESTRATE - CHALLENGE INVENTORY")
    lines.append("=" * 65)

    lines.append("\nSUMMARY")

    for key, value in inventory["summary"].items():
        lines.append(f"{key}: {value}")

    lines.append("\nCSV FILES")

    for item in inventory["csv_files"]:

        lines.append(
            f"\n{item['file']}"
        )

        lines.append(
            f"Readable: {item['readable']}"
        )

        lines.append(
            f"Rows: {item['rows']}"
        )

        lines.append(
            f"Columns: {', '.join(item['columns'])}"
        )

        if item["error"]:
            lines.append(f"Error: {item['error']}")

    lines.append("\nSQLITE DATABASES")

    for database in inventory["sqlite_databases"]:

        lines.append(
            f"\nDATABASE: {database['file']}"
        )

        lines.append(
            f"Readable: {database['readable']}"
        )

        for table in database["tables"]:

            lines.append(
                f"\n  TABLE: {table['table_name']}"
            )

            lines.append(
                f"  Rows: {table['row_count']}"
            )

            for column in table["columns"]:

                lines.append(
                    f"    - {column['name']} "
                    f"({column['type']})"
                )

        if database["error"]:
            lines.append(
                f"Error: {database['error']}"
            )

    lines.append("\nMEDIA")

    lines.append(
        f"Total media files: {inventory['media']['total_files']}"
    )

    for extension, count in inventory["media"]["extensions"].items():

        lines.append(
            f"{extension}: {count}"
        )

    lines.append("\nPROBLEM STATEMENT")

    problem = inventory["problem_statement"]

    lines.append(
        f"Readable: {problem['readable']}"
    )

    lines.append(
        f"Lines: {problem['line_count']}"
    )

    lines.append("\nHeadings:")

    for heading in problem["headings"]:
        lines.append(heading)

    lines.append("\nOUTPUT TEMPLATE")

    lines.append(
        json.dumps(
            inventory["output_template"],
            indent=2
        )
    )

    lines.append("\n" + "=" * 65)
    lines.append("END OF INVENTORY")
    lines.append("=" * 65)

    INVENTORY_TEXT.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )


# ============================================================
# MAIN
# ============================================================

def main():

    print("\n" + "=" * 65)
    print("HACKERRANK ORCHESTRATE - STEP 9")
    print("OFFICIAL CHALLENGE DATA INSPECTION")
    print("=" * 65)

    print("\nProject root:")
    print(ROOT)

    print("\nInspecting CSV files...")

    inventory = build_inventory()

    print("Inspecting SQLite databases...")
    print("Inspecting campaign media...")
    print("Inspecting problem statement...")
    print("Inspecting output template...")

    save_reports(inventory)

    summary = inventory["summary"]

    print("\n" + "-" * 65)
    print("CHALLENGE INVENTORY SUMMARY")
    print("-" * 65)

    for key, value in summary.items():
        print(f"{key}: {value}")

    print("\nReports generated successfully:")

    print(INVENTORY_JSON)
    print(INVENTORY_TEXT)

    print("\nStep 9 completed successfully!")


if __name__ == "__main__":
    main()
