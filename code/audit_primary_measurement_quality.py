
import json
from pathlib import Path
from collections import Counter, defaultdict

INPUT_FILE = Path("results/evidence_retrieval_sample.json")
OUTPUT_JSON = Path("results/primary_measurement_quality.json")
OUTPUT_TXT = Path("results/primary_measurement_quality.txt")


PROVISIONAL_TERMS = [
    "provisional",
    "pending",
    "qualification review still open",
    "rolling",
    "cumulative snapshot",
    "migration reconciliation",
    "reconciliation pending",
    "operational dashboard",
    "model checks"
]

FINAL_TERMS = [
    "signed review",
    "signed reconciliation",
    "final unique qualifying outcomes",
    "final attributed outcome",
    "final outcome",
    "reconciled unique",
    "deduplicated"
]


def classify_definition(definition):
    text = str(definition or "").strip().lower()

    if not text or text == "not provided":
        return "definition_missing"

    provisional_matches = [
        term for term in PROVISIONAL_TERMS if term in text
    ]

    final_matches = [
        term for term in FINAL_TERMS if term in text
    ]

    if provisional_matches:
        return "provisional_or_unresolved"

    if final_matches:
        return "final_or_reconciled_language"

    return "definition_needs_manual_review"


def main():
    with INPUT_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)

    cases = data.get("cases", [])

    classification_counts = Counter()
    event_classifications = defaultdict(Counter)
    flagged_records = []
    all_records = []
    seen_report_ids = set()

    for case in cases:
        request = case.get("request", {})
        evidence = case.get("evidence", {})

        requested_event = request.get("success_event")

        for report in evidence.get("outcome_reports", []):

            if report.get("event") != requested_event:
                continue

            if str(report.get("stage", "")).lower() != "outcome":
                continue

            definition = report.get("measurement_definition")
            classification = classify_definition(definition)

            report_id = report.get("report_id")

            record = {
                "case_id": case.get("case_id"),
                "campaign_id": case.get("campaign_id"),
                "requested_event": requested_event,
                "report_id": report_id,
                "delivery_id": report.get("delivery_id"),
                "count": report.get("count"),
                "reported_on": report.get("reported_on"),
                "settles_on": report.get("settles_on"),
                "evidence_status": report.get("evidence_status"),
                "measurement_definition": definition,
                "classification": classification
            }

            all_records.append(record)
            classification_counts[classification] += 1
            event_classifications[requested_event][classification] += 1

            if report_id:
                seen_report_ids.add(report_id)

            if classification != "final_or_reconciled_language":
                flagged_records.append(record)

    report = {
        "step": 29,
        "total_cases": len(cases),
        "matching_primary_outcome_records": len(all_records),
        "unique_report_ids": len(seen_report_ids),
        "classification_counts": dict(classification_counts),
        "event_classifications": {
            event: dict(counts)
            for event, counts in event_classifications.items()
        },
        "flagged_records": flagged_records,
        "all_records": all_records
    }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)

    OUTPUT_JSON.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    lines = [
        "=" * 75,
        "STEP 29 - PRIMARY MEASUREMENT QUALITY AUDIT",
        "=" * 75,
        f"Total cases: {len(cases)}",
        f"Matching primary outcome records: {len(all_records)}",
        f"Unique report IDs: {len(seen_report_ids)}",
        "",
        "MEASUREMENT DEFINITION CLASSIFICATIONS"
    ]

    for name, count in classification_counts.most_common():
        lines.append(f"{name}: {count}")

    lines.extend([
        "",
        "CLASSIFICATIONS BY SUCCESS EVENT"
    ])

    for event in sorted(event_classifications):
        lines.append(f"\n{event}")

        for name, count in event_classifications[event].most_common():
            lines.append(f"  {name}: {count}")

    lines.extend([
        "",
        "FLAGGED RECORDS",
        "(These require additional scrutiny, not automatic rejection.)"
    ])

    for record in flagged_records[:100]:
        lines.extend([
            "",
            f"Case: {record['case_id']}",
            f"Event: {record['requested_event']}",
            f"Report: {record['report_id']}",
            f"Delivery: {record['delivery_id']}",
            f"Count: {record['count']}",
            f"Reported: {record['reported_on']}",
            f"Settlement: {record['settles_on']}",
            f"Status: {record['evidence_status']}",
            f"Classification: {record['classification']}",
            f"Definition: {record['measurement_definition']}"
        ])

    if len(flagged_records) > 100:
        lines.append(
            f"\nAdditional flagged records are in the JSON file."
        )

    lines.extend([
        "",
        "OUTPUT FILES",
        str(OUTPUT_JSON),
        str(OUTPUT_TXT),
        "",
        "STEP 29 AUDIT COMPLETE"
    ])

    OUTPUT_TXT.write_text("\n".join(lines), encoding="utf-8")

    print("\n".join(lines))


if __name__ == "__main__":
    main()
