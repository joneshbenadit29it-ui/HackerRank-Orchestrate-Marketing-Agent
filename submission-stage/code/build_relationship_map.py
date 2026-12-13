
import csv
import json
import sqlite3
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "dataset"
RESULTS = ROOT / "results"

RESULTS.mkdir(exist_ok=True)

CSV_FILE = DATASET / "marketing_requests.csv"

DATABASES = {
    "case_scopes": "case_scopes.sqlite",
    "delivery_report": "delivery_report.sqlite",
    "ads": "ads.sqlite",
    "ad_limits": "ad_limits.sqlite",
    "outcome_reports": "outcome_reports.sqlite",
    "secondary_reports": "secondary_reports.sqlite",
    "ab_tests": "ab_tests.sqlite",
    "video_segment_metrics": "video_segment_metrics.sqlite",
}


def load_csv_rows(path):
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def load_table(database_path, table_name):
    if not database_path.exists():
        raise FileNotFoundError(f"Missing database: {database_path}")

    connection = sqlite3.connect(
        f"file:{database_path.as_posix()}?mode=ro",
        uri=True
    )
    connection.row_factory = sqlite3.Row

    try:
        rows = connection.execute(
            f'SELECT * FROM "{table_name}"'
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def values(rows, column):
    return {
        str(row[column])
        for row in rows
        if row.get(column) not in (None, "")
    }


def relationship(name, left_rows, left_column,
                 right_rows, right_column):
    left_values = values(left_rows, left_column)
    right_values = values(right_rows, right_column)
    matched = left_values & right_values

    return {
        "relationship": name,
        "left_column": left_column,
        "right_column": right_column,
        "left_unique_values": len(left_values),
        "right_unique_values": len(right_values),
        "matched_unique_values": len(matched),
        "left_unmatched_values": len(left_values - right_values),
        "right_unmatched_values": len(right_values - left_values),
        "match_percentage": round(
            len(matched) / len(left_values) * 100, 2
        ) if left_values else 0,
        "sample_matched_values": sorted(matched)[:5],
    }


def main():
    print("=" * 68)
    print("STEP 11 - DATABASE RELATIONSHIP VERIFICATION")
    print("=" * 68)

    if not CSV_FILE.exists():
        raise FileNotFoundError(f"Missing CSV file: {CSV_FILE}")

    requests = load_csv_rows(CSV_FILE)
    print(f"\nMarketing requests loaded: {len(requests)}")

    tables = {}

    for table_name, filename in DATABASES.items():
        db_path = DATASET / filename
        tables[table_name] = load_table(db_path, table_name)
        print(f"Loaded {table_name}: {len(tables[table_name])} rows")

    scopes = tables["case_scopes"]
    deliveries = tables["delivery_report"]
    ads = tables["ads"]
    limits = tables["ad_limits"]
    outcomes = tables["outcome_reports"]
    secondary = tables["secondary_reports"]
    ab_tests = tables["ab_tests"]
    video = tables["video_segment_metrics"]

    relationships = []

    # Request-to-scope relationship
    relationships.append(relationship(
        "marketing_requests.case_id -> case_scopes.case_id",
        requests, "case_id", scopes, "case_id"
    ))

    # Request-to-ad campaign relationship
    relationships.append(relationship(
        "marketing_requests.campaign_id -> ads.campaign_id",
        requests, "campaign_id", ads, "campaign_id"
    ))

    # Scope-to-delivery relationship
    relationships.append(relationship(
        "case_scopes.scope_id -> delivery_report.scope_id",
        scopes, "scope_id", deliveries, "scope_id"
    ))

    # Ad-to-delivery relationship
    relationships.append(relationship(
        "ads.ad_id -> delivery_report.ad_id",
        ads, "ad_id", deliveries, "ad_id"
    ))

    # Scope and ad limit relationships
    relationships.append(relationship(
        "case_scopes.scope_id -> ad_limits.scope_id",
        scopes, "scope_id", limits, "scope_id"
    ))

    relationships.append(relationship(
        "ads.ad_id -> ad_limits.ad_id",
        ads, "ad_id", limits, "ad_id"
    ))

    # Delivery-to-report relationships
    for name, rows in [
        ("outcome_reports", outcomes),
        ("secondary_reports", secondary),
        ("ab_tests", ab_tests),
        ("video_segment_metrics", video),
    ]:
        relationships.append(relationship(
            f"delivery_report.delivery_id -> {name}.delivery_id",
            deliveries, "delivery_id", rows, "delivery_id"
        ))

    # Verify the complete request -> scope -> delivery -> ad chain.
    scope_by_case = defaultdict(list)
    for scope in scopes:
        scope_by_case[str(scope["case_id"])].append(scope)

    delivery_by_scope = defaultdict(list)
    for delivery in deliveries:
        delivery_by_scope[str(delivery["scope_id"])].append(delivery)

    ad_campaign_by_id = {
        str(ad["ad_id"]): str(ad["campaign_id"])
        for ad in ads
    }

    chain_results = []
    for request in requests:
        case_id = str(request.get("case_id", ""))
        campaign_id = str(request.get("campaign_id", ""))

        matching_scopes = scope_by_case.get(case_id, [])
        matching_deliveries = []

        for scope in matching_scopes:
            matching_deliveries.extend(
                delivery_by_scope.get(str(scope["scope_id"]), [])
            )

        campaign_consistent = [
            delivery for delivery in matching_deliveries
            if ad_campaign_by_id.get(str(delivery["ad_id"])) == campaign_id
        ]

        chain_results.append({
            "case_id": case_id,
            "campaign_id": campaign_id,
            "matching_scope_count": len(matching_scopes),
            "matching_delivery_count": len(matching_deliveries),
            "campaign_consistent_delivery_count": len(campaign_consistent),
        })

    # Check whether limits match the exact scope/ad pair.
    limit_pairs = {
        (str(row["scope_id"]), str(row["ad_id"]))
        for row in limits
    }

    delivery_pairs = {
        (str(row["scope_id"]), str(row["ad_id"]))
        for row in deliveries
    }

    pair_matches = delivery_pairs & limit_pairs

    report = {
        "step": 11,
        "status": "completed",
        "marketing_request_count": len(requests),
        "database_row_counts": {
            name: len(rows) for name, rows in tables.items()
        },
        "verified_relationships": relationships,
        "request_scope_delivery_campaign_chain": {
            "request_count": len(chain_results),
            "requests_with_matching_scope": sum(
                item["matching_scope_count"] > 0
                for item in chain_results
            ),
            "requests_with_matching_delivery": sum(
                item["matching_delivery_count"] > 0
                for item in chain_results
            ),
            "requests_with_campaign_consistent_delivery": sum(
                item["campaign_consistent_delivery_count"] > 0
                for item in chain_results
            ),
            "sample_cases": chain_results[:10],
        },
        "scope_ad_limit_pair_check": {
            "unique_delivery_scope_ad_pairs": len(delivery_pairs),
            "pairs_also_found_in_ad_limits": len(pair_matches),
            "delivery_pairs_without_matching_limit": len(
                delivery_pairs - limit_pairs
            ),
        },
    }

    json_path = RESULTS / "database_relationship_map.json"
    text_path = RESULTS / "database_relationship_map.txt"

    with json_path.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=2)

    lines = [
        "STEP 11 - DATABASE RELATIONSHIP VERIFICATION",
        "=" * 60,
        f"Status: {report['status']}",
        f"Marketing requests: {len(requests)}",
        "",
        "DATABASE ROW COUNTS",
    ]

    for name, count in report["database_row_counts"].items():
        lines.append(f"{name}: {count}")

    lines.extend(["", "VERIFIED ID RELATIONSHIPS"])
    for item in relationships:
        lines.append(
            f"\n{item['relationship']}\n"
            f"  Matched unique IDs: {item['matched_unique_values']}\n"
            f"  Left unmatched: {item['left_unmatched_values']}\n"
            f"  Right unmatched: {item['right_unmatched_values']}\n"
            f"  Left-side match: {item['match_percentage']}%"
        )

    chain = report["request_scope_delivery_campaign_chain"]
    lines.extend([
        "",
        "REQUEST -> SCOPE -> DELIVERY -> CAMPAIGN CHECK",
        f"Requests with matching scope: "
        f"{chain['requests_with_matching_scope']}/{chain['request_count']}",
        f"Requests with matching delivery: "
        f"{chain['requests_with_matching_delivery']}/{chain['request_count']}",
        f"Requests with campaign-consistent delivery: "
        f"{chain['requests_with_campaign_consistent_delivery']}/{chain['request_count']}",
        "",
        "SCOPE/AD LIMIT PAIR CHECK",
        f"Delivery pairs: {report['scope_ad_limit_pair_check']['unique_delivery_scope_ad_pairs']}",
        f"Pairs also found in ad_limits: {report['scope_ad_limit_pair_check']['pairs_also_found_in_ad_limits']}",
        "",
        "IMPORTANT: A missing match is not automatically an error.",
        "Some records may be outside the relevant reporting period or scope.",
        "Review the IDs and reporting dates before using evidence.",
        "",
        f"JSON report: {json_path}",
    ])

    text_path.write_text("\n".join(lines), encoding="utf-8")

    print("\n" + "=" * 68)
    print("STEP 11 COMPLETED")
    print("=" * 68)
    print(f"JSON report: {json_path}")
    print(f"Text report: {text_path}")
    print("\nOpen database_relationship_map.txt to review the results.")


if __name__ == "__main__":
    main()
