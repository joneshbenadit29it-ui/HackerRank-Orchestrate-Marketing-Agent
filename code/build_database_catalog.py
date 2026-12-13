
import json
import sqlite3
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timezone


# ============================================================
# PROJECT PATHS
# ============================================================

ROOT = Path(__file__).resolve().parent.parent

DATASET_DIR = ROOT / "dataset"
RESULTS_DIR = ROOT / "results"

INVENTORY_FILE = RESULTS_DIR / "challenge_inventory.json"

OUTPUT_JSON = RESULTS_DIR / "database_evidence_catalog.json"
OUTPUT_TEXT = RESULTS_DIR / "database_evidence_catalog.txt"

SAMPLE_ROW_LIMIT = 3


# ============================================================
# GENERAL HELPERS
# ============================================================

def quote_identifier(identifier):
    """
    Safely quote a SQLite table or column identifier.
    """

    return '"' + str(identifier).replace('"', '""') + '"'


def make_json_safe(value):
    """
    Convert SQLite values into JSON-compatible values.
    """

    if isinstance(value, bytes):
        return {
            "type": "binary",
            "length_bytes": len(value),
            "preview": repr(value[:30])
        }

    if value is None:
        return None

    if isinstance(value, (str, int, float, bool)):
        return value

    return str(value)


def relative_path(path):
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def normalize_column_name(name):
    """
    Normalize a column name for candidate join discovery.
    """

    return str(name).strip().lower()


# ============================================================
# LOAD STEP 9 INVENTORY
# ============================================================

def load_inventory():

    if not INVENTORY_FILE.exists():
        raise FileNotFoundError(
            "Step 9 inventory is missing: "
            + str(INVENTORY_FILE)
        )

    with open(
        INVENTORY_FILE,
        "r",
        encoding="utf-8"
    ) as file:

        inventory = json.load(file)

    if "sqlite_databases" not in inventory:
        raise ValueError(
            "The inventory does not contain sqlite_databases."
        )

    return inventory


# ============================================================
# OPEN SQLITE DATABASE IN READ-ONLY MODE
# ============================================================

def open_read_only_database(path):

    uri = path.resolve().as_uri() + "?mode=ro"

    connection = sqlite3.connect(
        uri,
        uri=True
    )

    connection.row_factory = sqlite3.Row

    return connection


# ============================================================
# GET DATABASE TABLES
# ============================================================

def get_table_names(connection):

    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
          AND name NOT LIKE 'sqlite_%'
        ORDER BY name
        """
    ).fetchall()

    return [row["name"] for row in rows]


# ============================================================
# INSPECT TABLE COLUMNS
# ============================================================

def inspect_columns(connection, table_name):

    table_sql = quote_identifier(table_name)

    rows = connection.execute(
        f"PRAGMA table_info({table_sql})"
    ).fetchall()

    columns = []

    for row in rows:

        columns.append({
            "column_id": row["cid"],
            "name": row["name"],
            "declared_type": row["type"],
            "not_null": bool(row["notnull"]),
            "default_value": make_json_safe(row["dflt_value"]),
            "primary_key_position": row["pk"],
            "is_primary_key": bool(row["pk"]),
        })

    return columns


# ============================================================
# INSPECT FOREIGN KEYS
# ============================================================

def inspect_foreign_keys(connection, table_name):

    table_sql = quote_identifier(table_name)

    rows = connection.execute(
        f"PRAGMA foreign_key_list({table_sql})"
    ).fetchall()

    foreign_keys = []

    for row in rows:

        foreign_keys.append({
            "referenced_table": row["table"],
            "source_column": row["from"],
            "referenced_column": row["to"],
            "on_update": row["on_update"],
            "on_delete": row["on_delete"],
        })

    return foreign_keys


# ============================================================
# INSPECT INDEXES
# ============================================================

def inspect_indexes(connection, table_name):

    table_sql = quote_identifier(table_name)

    index_rows = connection.execute(
        f"PRAGMA index_list({table_sql})"
    ).fetchall()

    indexes = []

    for index_row in index_rows:

        index_name = index_row["name"]

        index_sql = quote_identifier(index_name)

        column_rows = connection.execute(
            f"PRAGMA index_info({index_sql})"
        ).fetchall()

        indexes.append({
            "name": index_name,
            "unique": bool(index_row["unique"]),
            "origin": index_row["origin"],
            "columns": [
                row["name"]
                for row in column_rows
            ],
        })

    return indexes


# ============================================================
# SAMPLE TABLE RECORDS
# ============================================================

def inspect_sample_rows(connection, table_name):

    table_sql = quote_identifier(table_name)

    rows = connection.execute(
        f"SELECT * FROM {table_sql} LIMIT ?",
        (SAMPLE_ROW_LIMIT,)
    ).fetchall()

    samples = []

    for row in rows:

        record = {}

        for key in row.keys():
            record[key] = make_json_safe(row[key])

        samples.append(record)

    return samples


# ============================================================
# TABLE STATISTICS
# ============================================================

def inspect_table_statistics(connection, table_name):

    table_sql = quote_identifier(table_name)

    count = connection.execute(
        f"SELECT COUNT(*) FROM {table_sql}"
    ).fetchone()[0]

    return {
        "row_count": count,
        "empty": count == 0,
    }


# ============================================================
# INSPECT ONE TABLE
# ============================================================

def inspect_table(connection, table_name):

    return {
        "table_name": table_name,

        "statistics": inspect_table_statistics(
            connection,
            table_name
        ),

        "columns": inspect_columns(
            connection,
            table_name
        ),

        "foreign_keys": inspect_foreign_keys(
            connection,
            table_name
        ),

        "indexes": inspect_indexes(
            connection,
            table_name
        ),

        "sample_rows": inspect_sample_rows(
            connection,
            table_name
        ),
    }


# ============================================================
# DISCOVER CANDIDATE JOIN COLUMNS
# ============================================================

def discover_candidate_joins(tables):

    column_locations = defaultdict(list)

    for table in tables:

        table_name = table["table_name"]

        for column in table["columns"]:

            column_name = normalize_column_name(
                column["name"]
            )

            column_locations[column_name].append(
                table_name
            )

    candidates = []

    for column_name, table_names in sorted(
        column_locations.items()
    ):

        unique_tables = sorted(set(table_names))

        if len(unique_tables) < 2:
            continue

        candidates.append({
            "column_name": column_name,
            "tables_sharing_column": unique_tables,
            "candidate_type": "HEURISTIC_ONLY",
            "verified_relationship": False,
            "warning": (
                "A shared column name does not prove that "
                "the values represent the same entity."
            ),
        })

    return candidates


# ============================================================
# INSPECT ONE SQLITE DATABASE
# ============================================================

def inspect_database(database_path):

    result = {
        "database_file": relative_path(database_path),
        "readable": False,
        "tables": [],
        "candidate_joins": [],
        "error": None,
    }

    connection = None

    try:

        connection = open_read_only_database(
            database_path
        )

        table_names = get_table_names(connection)

        for table_name in table_names:

            table_result = inspect_table(
                connection,
                table_name
            )

            result["tables"].append(
                table_result
            )

        result["candidate_joins"] = (
            discover_candidate_joins(
                result["tables"]
            )
        )

        result["readable"] = True

    except Exception as error:

        result["error"] = str(error)

    finally:

        if connection is not None:
            connection.close()

    return result


# ============================================================
# LOCATE DATABASE FILES
# ============================================================

def locate_database_files(inventory):

    database_paths = []

    for item in inventory["sqlite_databases"]:

        relative = item.get("file")

        if not relative:
            continue

        path = ROOT / relative

        if path.exists() and path.is_file():
            database_paths.append(path)

    # Also scan the dataset directory in case a database
    # was added after the Step 9 inventory was generated.

    discovered = (
        list(DATASET_DIR.rglob("*.sqlite"))
        + list(DATASET_DIR.rglob("*.sqlite3"))
        + list(DATASET_DIR.rglob("*.db"))
    )

    existing = {
        path.resolve()
        for path in database_paths
    }

    for path in discovered:

        if path.resolve() not in existing:
            database_paths.append(path)

    return sorted(
        database_paths,
        key=lambda path: str(path).lower()
    )


# ============================================================
# BUILD COMPLETE DATABASE CATALOG
# ============================================================

def build_catalog():

    inventory = load_inventory()

    database_paths = locate_database_files(
        inventory
    )

    catalog = {
        "project": "HackerRank Orchestrate December 2026",
        "step": 10,

        "generated_at_utc": datetime.now(
            timezone.utc
        ).isoformat(),

        "database_count": len(database_paths),

        "databases": [],

        "summary": {
            "readable_databases": 0,
            "failed_databases": 0,
            "total_tables": 0,
            "total_records": 0,
            "candidate_join_columns": 0,
            "declared_foreign_keys": 0,
        },

        "important_note": (
            "Candidate joins are based on matching column names. "
            "They are not verified relationships unless the "
            "database declares a foreign key or data-level "
            "validation confirms the relationship."
        ),
    }

    for database_path in database_paths:

        print(
            "\nInspecting:",
            relative_path(database_path)
        )

        database_result = inspect_database(
            database_path
        )

        catalog["databases"].append(
            database_result
        )

        if database_result["readable"]:

            catalog["summary"]["readable_databases"] += 1

        else:

            catalog["summary"]["failed_databases"] += 1

        for table in database_result["tables"]:

            catalog["summary"]["total_tables"] += 1

            catalog["summary"]["total_records"] += (
                table["statistics"]["row_count"]
            )

            catalog["summary"]["declared_foreign_keys"] += (
                len(table["foreign_keys"])
            )

        catalog["summary"]["candidate_join_columns"] += (
            len(database_result["candidate_joins"])
        )

    return catalog


# ============================================================
# SAVE JSON REPORT
# ============================================================

def save_json(catalog):

    with open(
        OUTPUT_JSON,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            catalog,
            file,
            indent=4,
            ensure_ascii=False
        )


# ============================================================
# SAVE HUMAN-READABLE REPORT
# ============================================================

def save_text(catalog):

    lines = []

    lines.append("=" * 70)
    lines.append("DATABASE EVIDENCE CATALOG")
    lines.append("HACKERRANK ORCHESTRATE DECEMBER 2026")
    lines.append("=" * 70)

    lines.append("\nSUMMARY")

    for key, value in catalog["summary"].items():

        lines.append(
            f"{key}: {value}"
        )

    for database in catalog["databases"]:

        lines.append("\n" + "=" * 70)

        lines.append(
            "DATABASE: " + database["database_file"]
        )

        lines.append(
            "Readable: " + str(database["readable"])
        )

        if database["error"]:
            lines.append(
                "Error: " + database["error"]
            )

        for table in database["tables"]:

            lines.append("\n" + "-" * 60)

            lines.append(
                "TABLE: " + table["table_name"]
            )

            lines.append(
                "Rows: "
                + str(table["statistics"]["row_count"])
            )

            lines.append("\nCOLUMNS")

            for column in table["columns"]:

                lines.append(
                    "  - "
                    + column["name"]
                    + " ["
                    + str(column["declared_type"])
                    + "]"
                )

            lines.append("\nDECLARED FOREIGN KEYS")

            if not table["foreign_keys"]:
                lines.append("  None declared.")

            for foreign_key in table["foreign_keys"]:

                lines.append(
                    "  "
                    + foreign_key["source_column"]
                    + " -> "
                    + foreign_key["referenced_table"]
                    + "."
                    + str(foreign_key["referenced_column"])
                )

            lines.append("\nINDEXES")

            if not table["indexes"]:
                lines.append("  None.")

            for index in table["indexes"]:

                lines.append(
                    "  "
                    + index["name"]
                    + " | columns: "
                    + ", ".join(index["columns"])
                    + " | unique: "
                    + str(index["unique"])
                )

            lines.append("\nSAMPLE RECORDS")

            for sample in table["sample_rows"]:

                lines.append(
                    json.dumps(
                        sample,
                        ensure_ascii=False
                    )
                )

        lines.append("\nCANDIDATE JOIN COLUMNS")

        if not database["candidate_joins"]:
            lines.append("  No shared column names found.")

        for candidate in database["candidate_joins"]:

            lines.append(
                "  "
                + candidate["column_name"]
                + " -> "
                + ", ".join(
                    candidate["tables_sharing_column"]
                )
                + " [NOT VERIFIED]"
            )

    lines.append("\n" + "=" * 70)
    lines.append("END OF DATABASE EVIDENCE CATALOG")
    lines.append("=" * 70)

    OUTPUT_TEXT.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )


# ============================================================
# MAIN
# ============================================================

def main():

    print("\n" + "=" * 70)
    print("STEP 10 - DATABASE EVIDENCE CATALOG")
    print("=" * 70)

    if not DATASET_DIR.exists():
        raise FileNotFoundError(
            "Official dataset directory not found."
        )

    catalog = build_catalog()

    save_json(catalog)
    save_text(catalog)

    print("\n" + "-" * 70)
    print("DATABASE CATALOG SUMMARY")
    print("-" * 70)

    for key, value in catalog["summary"].items():

        print(
            f"{key}: {value}"
        )

    print("\nReports created:")

    print(OUTPUT_JSON)
    print(OUTPUT_TEXT)

    if catalog["summary"]["failed_databases"] > 0:

        print(
            "\nWARNING: Some databases could not be inspected."
        )

        raise SystemExit(1)

    if catalog["database_count"] == 0:

        print(
            "\nERROR: No SQLite databases were discovered."
        )

        raise SystemExit(1)

    print("\nStep 10 completed successfully!")


if __name__ == "__main__":
    main()
