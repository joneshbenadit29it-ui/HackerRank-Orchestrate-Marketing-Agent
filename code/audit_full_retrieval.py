
import json
import operator
from pathlib import Path
from collections import Counter

INPUT_FILE = Path("results/evidence_retrieval_sample.json")
OUTPUT_JSON = Path("results/full_evidence_audit.json")
OUTPUT_TXT = Path("results/full_evidence_audit.txt")

OPERATORS = {
    "<=": operator.le,
    "<": operator.lt,
    ">=": operator.ge,
    ">": operator.gt,
    "==": operator.eq,
}


def safe_number(value):
    try:
        if value is None:
            return None
        number = float(value)
        if number != number:
            return None
        return number
    except (TypeError, ValueError):
        return None


def audit_case(case):
    request = case.get("request", {})
    evidence = case.get("evidence", {})
    counts = case.get("evidence_counts", {})

    case_id = case.get("case_id")
    success_event = request.get("success_event")
    secondary_metric = request.get("secondary_metric")

    # --------------------------------------------------
    # PRIMARY SUCCESS EVENT AUDIT
    # --------------------------------------------------

    outcome_reports = evidence.get("outcome_reports", [])

    matching_primary = [
        report for report in outcome_reports
        if report.get("event") == success_event
    ]

    matching_outcome_stage = [
        report for report in matching_primary
        if str(report.get("stage", "")).lower() == "outcome"
    ]

    confirmed_primary = [
        report for report in matching_outcome_stage
        if report.get("evidence_status") == "confirmed"
        and safe_number(report.get("count")) is not None
    ]

    pending_primary = [
        report for report in matching_outcome_stage
        if report.get("evidence_status") == "pending"
    ]

    primary_values = [
        safe_number(report.get("count"))
        for report in confirmed_primary
    ]

    primary_total = (
        sum(primary_values)
        if primary_values
        else None
    )

    if confirmed_primary:
        primary_status = "confirmed"
    elif pending_primary:
        primary_status = "pending"
    elif matching_outcome_stage:
        primary_status = "unavailable"
    else:
        primary_status = "missing_requested_event"

    # --------------------------------------------------
    # SECONDARY PROTECTED METRIC AUDIT
    # --------------------------------------------------

    secondary_reports = evidence.get("secondary_reports", [])

    matching_secondary = [
        report for report in secondary_reports
        if report.get("metric") == secondary_metric
    ]

    confirmed_secondary = [
        report for report in matching_secondary
        if report.get("evidence_status") == "confirmed"
        and safe_number(report.get("calculated_rate")) is not None
    ]

    pending_secondary = [
        report for report in matching_secondary
        if report.get("evidence_status") == "pending"
    ]

    partial_secondary = [
        report for report in matching_secondary
        if report.get("evidence_status") == "partial_window"
    ]

    unavailable_secondary = [
        report for report in matching_secondary
        if report.get("evidence_status") == "unavailable"
    ]

    secondary_operator = request.get("secondary_operator")
    secondary_limit = safe_number(request.get("secondary_limit_pct"))

    secondary_rates = [
        safe_number(report.get("calculated_rate"))
        for report in confirmed_secondary
    ]

    secondary_limit_results = []

    if secondary_operator in OPERATORS and secondary_limit is not None:
        for rate in secondary_rates:
            # Convert the measured rate to percentage points.
            rate_pct = rate * 100

            meets_limit = OPERATORS[secondary_operator](
                rate_pct,
                secondary_limit
            )

            secondary_limit_results.append({
                "rate_pct": rate_pct,
                "operator": secondary_operator,
                "limit_pct": secondary_limit,
                "meets_limit": bool(meets_limit)
            })

    if secondary_limit_results:
        if all(item["meets_limit"] for item in secondary_limit_results):
            secondary_limit_status = "all_confirmed_reports_meet_limit"
        elif any(not item["meets_limit"] for item in secondary_limit_results):
            secondary_limit_status = "at_least_one_report_exceeds_limit"
    elif pending_secondary:
        secondary_limit_status = "pending_evidence"
    elif partial_secondary:
        secondary_limit_status = "partial_window"
    elif unavailable_secondary:
        secondary_limit_status = "unavailable"
    else:
        secondary_limit_status = "no_matching_report"

    # --------------------------------------------------
    # SCOPE AND BUDGET AUDIT
    # --------------------------------------------------

    scopes = evidence.get("scopes", [])

    eligible_scopes = [
        scope for scope in scopes
        if safe_number(scope.get("eligible")) == 1
    ]

    request_budget = safe_number(request.get("budget_usd"))

    scope_limits = [
        safe_number(scope.get("max_spend_usd"))
        for scope in eligible_scopes
    ]

    valid_scope_limits = [
        value for value in scope_limits
        if value is not None
    ]

    if request_budget is not None and valid_scope_limits:
        total_scope_limit = sum(valid_scope_limits)
        effective_budget_limit = min(
            request_budget,
            total_scope_limit
        )
        budget_scope_status = "scope_limit_available"
    elif request_budget is not None:
        total_scope_limit = None
        effective_budget_limit = None
        budget_scope_status = "scope_limit_missing"
    else:
        total_scope_limit = None
        effective_budget_limit = None
        budget_scope_status = "request_budget_missing"

    # --------------------------------------------------
    # CASE RESULT
    # --------------------------------------------------

    return {
        "case_id": case_id,
        "campaign_id": case.get("campaign_id"),
        "as_of": case.get("as_of"),

        "objective": request.get("objective"),
        "success_event": success_event,

        "primary_audit": {
            "matching_event_reports": len(matching_primary),
            "matching_outcome_stage_reports": len(matching_outcome_stage),
            "confirmed_reports": len(confirmed_primary),
            "pending_reports": len(pending_primary),
            "confirmed_count_total": primary_total,
            "status": primary_status
        },

        "secondary_audit": {
            "requested_metric": secondary_metric,
            "matching_reports": len(matching_secondary),
            "confirmed_reports": len(confirmed_secondary),
            "pending_reports": len(pending_secondary),
            "partial_window_reports": len(partial_secondary),
            "unavailable_reports": len(unavailable_secondary),
            "limit_checks": secondary_limit_results,
            "limit_status": secondary_limit_status
        },

        "scope_budget_audit": {
            "total_scopes": len(scopes),
            "eligible_scopes": len(eligible_scopes),
            "request_budget_usd": request_budget,
            "eligible_scope_limits_usd": total_scope_limit,
            "effective_budget_limit_usd": effective_budget_limit,
            "status": budget_scope_status
        },

        "evidence_counts": counts
    }


def main():
    print("=" * 70)
    print("STEP 27 - FULL DATASET EVIDENCE QUALITY AUDIT")
    print("=" * 70)

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Input file not found: {INPUT_FILE}"
        )

    with INPUT_FILE.open("r", encoding="utf-8") as file:
        data = json.load(file)

    cases = data.get("cases", [])

    results = [audit_case(case) for case in cases]

    primary_statuses = Counter(
        item["primary_audit"]["status"]
        for item in results
    )

    secondary_statuses = Counter(
        item["secondary_audit"]["limit_status"]
        for item in results
    )

    secondary_report_statuses = Counter()

    for item in results:
        audit = item["secondary_audit"]

        if audit["confirmed_reports"]:
            secondary_report_statuses["confirmed"] += 1

        if audit["pending_reports"]:
            secondary_report_statuses["pending"] += 1

        if audit["partial_window_reports"]:
            secondary_report_statuses["partial_window"] += 1

        if audit["unavailable_reports"]:
            secondary_report_statuses["unavailable"] += 1

    validation_errors = []

    case_ids = [item["case_id"] for item in results]

    if len(case_ids) != len(set(case_ids)):
        validation_errors.append("Duplicate case IDs detected.")

    if len(results) != data.get("processed_cases"):
        validation_errors.append(
            "Processed case count does not match the JSON summary."
        )

    if data.get("validation_errors"):
        validation_errors.append(
            "The original evidence retriever reported validation errors."
        )

    report = {
        "step": 27,
        "total_cases_audited": len(results),
        "validation_errors": validation_errors,
        "primary_status_summary": dict(primary_statuses),
        "secondary_limit_status_summary": dict(secondary_statuses),
        "secondary_report_coverage_summary": dict(
            secondary_report_statuses
        ),
        "cases": results
    }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_JSON.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=2, ensure_ascii=False)

    lines = [
        "=" * 70,
        "STEP 27 - FULL DATASET EVIDENCE QUALITY AUDIT",
        "=" * 70,
        f"Total cases audited: {len(results)}",
        "",
        "PRIMARY SUCCESS EVENT STATUS"
    ]

    for status, count in sorted(primary_statuses.items()):
        lines.append(f"{status}: {count}")

    lines.extend([
        "",
        "SECONDARY PROTECTED METRIC LIMIT STATUS"
    ])

    for status, count in sorted(secondary_statuses.items()):
        lines.append(f"{status}: {count}")

    lines.extend([
        "",
        "SECONDARY REPORT COVERAGE"
    ])

    for status, count in sorted(secondary_report_statuses.items()):
        lines.append(f"{status}: {count}")

    lines.extend([
        "",
        "VALIDATION ERRORS"
    ])

    if validation_errors:
        lines.extend(validation_errors)
    else:
        lines.append("None")

    lines.extend([
        "",
        "OUTPUT FILES",
        str(OUTPUT_JSON),
        str(OUTPUT_TXT),
        "",
        "STEP 27 AUDIT COMPLETE"
    ])

    OUTPUT_TXT.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )

    print("\n".join(lines))


if __name__ == "__main__":
    main()
