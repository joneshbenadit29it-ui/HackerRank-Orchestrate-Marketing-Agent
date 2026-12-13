
import json
from pathlib import Path
from collections import Counter, defaultdict

BASE_DIR = Path(__file__).resolve().parent.parent
INPUT_FILE = BASE_DIR / "results" / "evidence_retrieval_sample.json"
OUTPUT_JSON = BASE_DIR / "results" / "primary_selection_audit.json"
OUTPUT_TXT = BASE_DIR / "results" / "primary_selection_audit.txt"


def main():
    print("=" * 75)
    print("STEP 32 - PRIMARY MEASUREMENT SELECTION AUDIT")
    print("=" * 75)

    if not INPUT_FILE.exists():
        raise FileNotFoundError(f"Input file not found: {INPUT_FILE}")

    with INPUT_FILE.open("r", encoding="utf-8") as file:
        data = json.load(file)

    cases = data.get("cases", [])

    status_counts = Counter()
    reason_counts = Counter()
    case_status_counts = Counter()

    selected_total = 0
    confirmed_missing_count = []
    duplicate_selected_deliveries = []
    cases_needing_review = []
    selected_reports = []

    for case in cases:
        request = case.get("request", {})
        case_id = request.get("case_id", case.get("case_id"))
        requested_event = request.get("success_event")

        reports = case.get("evidence", {}).get("outcome_reports", [])

        selected_by_delivery = defaultdict(list)
        case_review_reasons = []

        for report in reports:
            if report.get("event") != requested_event:
                continue

            status = report.get("primary_measurement_status", "missing_status")
            reason = report.get("primary_selection_reason", "missing_reason")
            selected = report.get("primary_report_selected") is True

            status_counts[status] += 1
            reason_counts[reason] += 1

            if selected:
                selected_total += 1
                delivery_id = report.get("delivery_id")

                selected_by_delivery[delivery_id].append(report)

                selected_reports.append({
                    "case_id": case_id,
                    "delivery_id": delivery_id,
                    "report_id": report.get("report_id"),
                    "count": report.get("count"),
                    "status": status,
                    "reason": reason,
                    "measurement_definition": report.get(
                        "measurement_definition"
                    )
                })

                if status == "confirmed" and report.get("count") is None:
                    confirmed_missing_count.append({
                        "case_id": case_id,
                        "delivery_id": delivery_id,
                        "report_id": report.get("report_id")
                    })

            if status in ("pending", "provisional", "manual_review",
                          "unavailable", "missing_status"):
                case_review_reasons.append({
                    "report_id": report.get("report_id"),
                    "delivery_id": report.get("delivery_id"),
                    "status": status,
                    "reason": reason,
                    "count": report.get("count"),
                    "definition": report.get("measurement_definition")
                })

        for delivery_id, selected in selected_by_delivery.items():
            if len(selected) > 1:
                duplicate_selected_deliveries.append({
                    "case_id": case_id,
                    "delivery_id": delivery_id,
                    "selected_report_ids": [
                        report.get("report_id") for report in selected
                    ]
                })

        if case_review_reasons:
            cases_needing_review.append({
                "case_id": case_id,
                "issues": case_review_reasons
            })

        audit = case.get("primary_measurement_audit", {})
        for key, value in audit.items():
            if key in ("confirmed", "pending", "provisional",
                       "manual_review", "unavailable", "superseded"):
                case_status_counts[key] += value or 0

    result = {
        "step": 32,
        "cases_audited": len(cases),
        "selected_primary_reports": selected_total,
        "selected_report_status_counts": dict(status_counts),
        "selection_reason_counts": dict(reason_counts),
        "case_audit_status_totals": dict(case_status_counts),
        "confirmed_reports_with_missing_count": confirmed_missing_count,
        "duplicate_selected_deliveries": duplicate_selected_deliveries,
        "cases_needing_review": cases_needing_review,
        "selected_reports": selected_reports
    }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_JSON.open("w", encoding="utf-8") as file:
        json.dump(result, file, indent=2, ensure_ascii=False)

    lines = [
        "=" * 75,
        "STEP 32 - PRIMARY MEASUREMENT SELECTION AUDIT",
        "=" * 75,
        f"Cases audited: {len(cases)}",
        f"Selected primary reports: {selected_total}",
        "",
        "SELECTED REPORT STATUS COUNTS"
    ]

    for status, count in sorted(status_counts.items()):
        lines.append(f"{status}: {count}")

    lines.extend([
        "",
        "SELECTION REASON COUNTS"
    ])

    for reason, count in sorted(reason_counts.items()):
        lines.append(f"{reason}: {count}")

    lines.extend([
        "",
        f"Confirmed reports with missing count: {len(confirmed_missing_count)}",
        f"Duplicate selected deliveries: {len(duplicate_selected_deliveries)}",
        f"Cases needing review: {len(cases_needing_review)}",
        "",
        "CASE AUDIT STATUS TOTALS"
    ])

    for status, count in sorted(case_status_counts.items()):
        lines.append(f"{status}: {count}")

    lines.extend([
        "",
        f"JSON report: {OUTPUT_JSON}",
        f"Text report: {OUTPUT_TXT}",
        "",
        "STEP 32 AUDIT COMPLETE."
    ])

    report_text = "\n".join(lines)

    OUTPUT_TXT.write_text(report_text, encoding="utf-8")

    print(report_text)


if __name__ == "__main__":
    main()
