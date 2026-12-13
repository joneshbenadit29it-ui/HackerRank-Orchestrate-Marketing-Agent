
import json
from pathlib import Path
from collections import Counter, defaultdict

INPUT_FILE = Path("results/evidence_retrieval_sample.json")
OUTPUT_FILE = Path("results/objective_patterns_audit.txt")


def main():
    with INPUT_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)

    cases = data["cases"]

    objective_counts = Counter()
    event_counts = Counter()
    objective_event_counts = Counter()
    secondary_metric_counts = Counter()

    event_stage_counts = defaultdict(Counter)
    event_definitions = defaultdict(Counter)
    event_value_counts = defaultdict(Counter)

    missing_primary_events = []
    missing_outcome_stage = []
    missing_primary_values = []

    secondary_limits = defaultdict(Counter)

    for case in cases:
        request = case.get("request", {})
        evidence = case.get("evidence", {})

        objective = request.get("objective") or "MISSING"
        success_event = request.get("success_event") or "MISSING"
        secondary_metric = request.get("secondary_metric") or "MISSING"

        objective_counts[objective] += 1
        event_counts[success_event] += 1
        objective_event_counts[(objective, success_event)] += 1
        secondary_metric_counts[secondary_metric] += 1

        reports = [
            r for r in evidence.get("outcome_reports", [])
            if r.get("event") == success_event
        ]

        if not reports:
            missing_primary_events.append(case.get("case_id"))

        outcome_reports = [
            r for r in reports
            if str(r.get("stage", "")).lower() == "outcome"
        ]

        if not outcome_reports:
            missing_outcome_stage.append(case.get("case_id"))

        for report in reports:
            stage = report.get("stage") or "MISSING"
            definition = (
                report.get("measurement_definition") or "NOT PROVIDED"
            )
            value_status = (
                "numeric" if report.get("count") is not None
                else "missing_value"
            )

            event_stage_counts[success_event][stage] += 1
            event_definitions[success_event][definition] += 1
            event_value_counts[success_event][value_status] += 1

        if outcome_reports and not any(
            r.get("count") is not None for r in outcome_reports
        ):
            missing_primary_values.append(case.get("case_id"))

        metric_reports = [
            r for r in evidence.get("secondary_reports", [])
            if r.get("metric") == secondary_metric
        ]

        for report in metric_reports:
            status = report.get("evidence_status") or "MISSING"
            secondary_limits[secondary_metric][status] += 1

    lines = [
        "=" * 75,
        "STEP 28 - OBJECTIVE AND SUCCESS EVENT PATTERN AUDIT",
        "=" * 75,
        f"Total cases: {len(cases)}",
        "",
        "OBJECTIVE COUNTS"
    ]

    for name, count in objective_counts.most_common():
        lines.append(f"{name}: {count}")

    lines.extend(["", "SUCCESS EVENT COUNTS"])

    for name, count in event_counts.most_common():
        lines.append(f"{name}: {count}")

    lines.extend(["", "OBJECTIVE + SUCCESS EVENT COMBINATIONS"])

    for (objective, event), count in objective_event_counts.most_common():
        lines.append(f"{objective} | {event}: {count}")

    lines.extend(["", "SECONDARY METRIC COUNTS"])

    for name, count in secondary_metric_counts.most_common():
        lines.append(f"{name}: {count}")

    lines.extend(["", "PRIMARY EVENT REPORT STAGES"])

    for event, stages in sorted(event_stage_counts.items()):
        lines.append(f"\n{event}")
        for stage, count in stages.most_common():
            lines.append(f"  {stage}: {count}")

    lines.extend(["", "PRIMARY EVENT MEASUREMENT DEFINITIONS"])

    for event, definitions in sorted(event_definitions.items()):
        lines.append(f"\n{event}")
        for definition, count in definitions.most_common():
            lines.append(f"  [{count}] {definition}")

    lines.extend(["", "PRIMARY EVENT VALUE AVAILABILITY"])

    for event, statuses in sorted(event_value_counts.items()):
        lines.append(f"\n{event}")
        for status, count in statuses.items():
            lines.append(f"  {status}: {count}")

    lines.extend([
        "",
        "MISSING PRIMARY EVIDENCE CHECKS",
        f"Cases with no matching success event: {len(missing_primary_events)}",
        f"Cases with no outcome-stage report: {len(missing_outcome_stage)}",
        f"Cases with outcome reports but no numeric value: {len(missing_primary_values)}",
        "",
        "CASE IDS WITH MISSING PRIMARY EVENTS"
    ])

    lines.extend(missing_primary_events[:100] or ["None"])

    lines.extend([
        "",
        "CASE IDS WITH NO OUTCOME-STAGE REPORT"
    ])

    lines.extend(missing_outcome_stage[:100] or ["None"])

    lines.extend([
        "",
        "CASE IDS WITH NO NUMERIC PRIMARY VALUE"
    ])

    lines.extend(missing_primary_values[:100] or ["None"])

    lines.extend([
        "",
        "STEP 28 INSPECTION COMPLETE"
    ])

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text("\n".join(lines), encoding="utf-8")

    print("\n".join(lines))
    print(f"\nSaved report: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
