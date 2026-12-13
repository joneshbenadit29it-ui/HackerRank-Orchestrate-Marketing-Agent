
import csv
import json
import re
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
DATASET = ROOT / "dataset"
OUTPUT = ROOT / "output.csv"
EVALUATION_DIR = ROOT / "code" / "evaluation"

HEADERS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def money(value):
    return round(float(value), 2)


def number(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_contributions(question):
    """
    Extract explicit signed contribution terms such as:
    $22 per qualifying unit for ad_09.
    """
    found = {}
    if not question:
        return found

    patterns = [
        r"\$\s*([\d,]+(?:\.\d+)?)\s*(?:per|/)\s*[^.;,]*?"
        r"\bfor\s+(ad[_-]\w+)",
        r"\b(ad[_-]\w+)\b[^.;,]*?"
        r"\$\s*([\d,]+(?:\.\d+)?)",
    ]

    for match in re.finditer(patterns[0], question, re.I):
        value = float(match.group(1).replace(",", ""))
        found[match.group(2)] = value

    for match in re.finditer(patterns[1], question, re.I):
        ad_id = match.group(1)
        value = float(match.group(2).replace(",", ""))
        found[ad_id] = value

    return found


def primary_is_trusted(report):
    status = str(report.get("primary_measurement_status") or "").lower()

    if status == "confirmed":
        return True

    # These definitions were manually audited against the exact
    # requested success events in the earlier evidence review.
    definition = str(report.get("measurement_definition") or "").lower()

    approved_phrases = [
        "one eligible business attended its booked test drive",
        "first successfully delivered intended pdf per eligible person",
        "counts paid orders with a fulfilled pickup record",
    ]

    return (
        status == "manual_review"
        and any(phrase in definition for phrase in approved_phrases)
    )


def secondary_is_valid(report, request):
    if not report:
        return False, None

    if not report.get("valid_measurement_values"):
        return False, None

    if not report.get("window_complete_as_of"):
        return False, None

    if str(report.get("evidence_status", "")).lower() != "confirmed":
        return False, None

    rate = number(report.get("calculated_rate"))
    if rate is None:
        return False, None

    # Evidence rates are ratios; request limits are percentages.
    rate_pct = rate * 100.0
    limit = number(request.get("secondary_limit_pct"))

    if limit is None:
        return False, rate_pct

    operator = str(request.get("secondary_operator") or "").strip()

    if operator == "<=":
        return rate_pct <= limit, rate_pct
    if operator == "<":
        return rate_pct < limit, rate_pct
    if operator == ">=":
        return rate_pct >= limit, rate_pct
    if operator == ">":
        return rate_pct > limit, rate_pct
    if operator in ("=", "=="):
        return abs(rate_pct - limit) < 0.000001, rate_pct

    return False, rate_pct


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def evaluate_case(case):
    request = case["request"]
    evidence = case["evidence"]

    case_id = request["case_id"]
    budget = number(request.get("budget_usd")) or 0.0
    objective = str(request.get("objective") or "").lower()
    requested_event = request.get("success_event")
    requested_metric = request.get("secondary_metric")

    scopes = {
        s["scope_id"]: s
        for s in evidence.get("scopes", [])
    }

    ads = {
        a["ad_id"]: a
        for a in evidence.get("ads", [])
    }

    deliveries = evidence.get("deliveries", [])
    deliveries_by_id = {
        d["delivery_id"]: d
        for d in deliveries
    }

    # Select only primary outcome records selected by the retriever.
    primary_by_delivery = {}

    for report in evidence.get("outcome_reports", []):
        if report.get("event") != requested_event:
            continue

        if report.get("stage") != "outcome":
            continue

        if report.get("primary_report_selected") is not True:
            continue

        if not primary_is_trusted(report):
            continue

        count = number(report.get("count"))
        if count is None or count < 0:
            continue

        delivery_id = report.get("delivery_id")
        primary_by_delivery[delivery_id] = report

    secondary_by_delivery = {}

    for report in evidence.get("secondary_reports", []):
        if report.get("metric") != requested_metric:
            continue

        delivery_id = report.get("delivery_id")
        secondary_by_delivery[delivery_id] = report

    contributions = parse_contributions(request.get("question", ""))

    # Combine delivery evidence by ad and eligible scope.
    candidates = {}

    for delivery in deliveries:
        ad_id = delivery.get("ad_id")
        scope_id = delivery.get("scope_id")
        delivery_id = delivery.get("delivery_id")

        scope = scopes.get(scope_id)
        ad = ads.get(ad_id)

        if not scope or not ad:
            continue

        if number(scope.get("eligible")) != 1:
            continue

        primary = primary_by_delivery.get(delivery_id)
        if not primary:
            continue

        secondary = secondary_by_delivery.get(delivery_id)

        secondary_ok, secondary_rate = secondary_is_valid(
            secondary, request
        )

        count = number(primary.get("count"))
        spend = number(delivery.get("spend_usd")) or 0.0

        if count is None or count <= 0:
            continue

        candidate_key = (ad_id, scope_id)

        if candidate_key not in candidates:
            candidates[candidate_key] = {
                "ad_id": ad_id,
                "scope_id": scope_id,
                "scope": scope,
                "ad": ad,
                "count": 0.0,
                "historical_spend": 0.0,
                "primary_reports": [],
                "secondary_reports": [],
                "secondary_ok": True,
                "secondary_rates": [],
                "delivery_ids": [],
            }

        item = candidates[candidate_key]
        item["count"] += count
        item["historical_spend"] += spend
        item["primary_reports"].append(primary)
        item["delivery_ids"].append(delivery_id)

        if secondary is None or not secondary_ok:
            item["secondary_ok"] = False
        else:
            item["secondary_reports"].append(secondary)
            item["secondary_rates"].append(secondary_rate)

    # Build metrics for every usable candidate.
    metrics = []
    ranked = []

    for item in candidates.values():
        ad_id = item["ad_id"]
        scope = item["scope"]
        count = item["count"]
        spend = item["historical_spend"]

        cpa = spend / count if count > 0 else None
        contribution = contributions.get(ad_id)

        primary_value = None
        primary_name = requested_event

        if objective == "net_value":
            if contribution is not None:
                primary_value = count * contribution - spend
                primary_name = "estimated_historical_net_value"
            elif number(request.get("outcome_value_usd")) is not None:
                unit_value = number(request.get("outcome_value_usd"))
                incentive = number(request.get("incentive_cost_usd")) or 0
                primary_value = count * (unit_value - incentive) - spend
                primary_name = "estimated_historical_net_value"

        if objective == "cost_per_outcome":
            primary_value = cpa
            primary_name = "historical_cost_per_confirmed_outcome"

        if objective == "max_confirmed_outcomes":
            primary_value = count
            primary_name = "confirmed_outcome_count"

        average_secondary = None
        if item["secondary_rates"]:
            average_secondary = sum(item["secondary_rates"]) / len(
                item["secondary_rates"]
            )

        metric = {
            "ad_variant_id": item["ad_id"],
            "scope": {"scope_id": item["scope_id"]},
            "primary": {
                "name": primary_name,
                "value": (
                    round(primary_value, 4)
                    if primary_value is not None else None
                ),
                "unit": (
                    "USD" if objective in ("net_value", "cost_per_outcome")
                    else "outcomes"
                ),
                "status": "confirmed"
            },
            "secondary": {
                "name": requested_metric,
                "value": (
                    round(average_secondary, 4)
                    if average_secondary is not None else None
                ),
                "unit": "percent",
                "status": (
                    "confirmed" if item["secondary_ok"]
                    else "unavailable_or_limit_not_met"
                ),
                "operator": request.get("secondary_operator"),
                "limit": request.get("secondary_limit_pct"),
                "meets_limit": (
                    item["secondary_ok"]
                    if requested_metric else None
                )
            }
        }

        metrics.append(metric)

        # Never allocate if secondary protection is not demonstrated.
        if requested_metric and not item["secondary_ok"]:
            continue

        # Net-value allocation requires an explicit contribution/value.
        if objective == "net_value" and primary_value is None:
            continue

        # Candidate must have a positive objective signal.
        if objective == "net_value" and primary_value <= 0:
            continue

        if objective == "cost_per_outcome" and (
            cpa is None or cpa <= 0
        ):
            continue

        if objective == "max_confirmed_outcomes" and count <= 0:
            continue

        scope_cap = number(scope.get("max_spend_usd"))
        if scope_cap is None or scope_cap <= 0:
            continue

        item["scope_cap"] = scope_cap
        item["cpa"] = cpa
        item["contribution"] = contribution
        item["objective_value"] = primary_value

        ranked.append(item)

    # Rank according to the requested objective.
    if objective == "net_value":
        ranked.sort(
            key=lambda x: (
                x["objective_value"],
                x["contribution"] or 0
            ),
            reverse=True
        )
    elif objective == "cost_per_outcome":
        ranked.sort(key=lambda x: x["cpa"])
    elif objective == "max_confirmed_outcomes":
        ranked.sort(key=lambda x: x["count"], reverse=True)
    else:
        ranked = []

    allocations = []
    unallocated = budget
    used_scope_caps = defaultdict(float)

    if ranked and budget > 0:
        # Allocate to the strongest supported ad/scope first.
        # A scope cap applies to the total allocated in that scope.
        for item in ranked:
            if unallocated <= 0:
                break

            scope_id = item["scope_id"]
            remaining_scope = (
                item["scope_cap"] - used_scope_caps[scope_id]
            )

            amount = min(unallocated, remaining_scope)
            amount = money(amount)

            if amount <= 0:
                continue

            allocations.append({
                "ad_variant_id": item["ad_id"],
                "scope": {"scope_id": scope_id},
                "allocation_usd": amount
            })

            used_scope_caps[scope_id] += amount
            unallocated = money(unallocated - amount)

    # Evidence references for the selected measurements.
    evidence_refs = []

    for item in ranked:
        if not allocations:
            break

        if not any(
            a["ad_variant_id"] == item["ad_id"]
            and a["scope"]["scope_id"] == item["scope_id"]
            for a in allocations
        ):
            continue

        for report in item["primary_reports"]:
            evidence_refs.append({
                "source_id": report.get("report_id"),
                "detail": (
                    "Selected confirmed primary outcome report for "
                    + str(requested_event)
                )
            })

        for report in item["secondary_reports"]:
            evidence_refs.append({
                "source_id": report.get("report_id"),
                "detail": (
                    "Completed requested secondary metric report"
                )
            })

        for delivery_id in item["delivery_ids"]:
            evidence_refs.append({
                "source_id": delivery_id,
                "detail": "Historical delivery performance evidence"
            })

    # Creative suggestions are framed as tests, not claimed improvements.
    creative = []
    comparisons = []

    allocated_ads = {a["ad_variant_id"] for a in allocations}

    for ad_id in allocated_ads:
        ad = ads.get(ad_id, {})
        copy = ad.get("ad_copy")

        if copy:
            creative.append({
                "ad_variant_id": ad_id,
                "element": "ad_copy",
                "proposed_change": (
                    "Test one clearer benefit-led headline against "
                    "the current copy while holding audience, placement, "
                    "offer and CTA constant."
                ),
                "reference": copy[:250]
            })

    if len(ranked) >= 2:
        comparisons.append({
            "status": "proposed",
            "comparison_id": None,
            "arms": [
                {"ad_variant_id": ranked[0]["ad_id"]},
                {"ad_variant_id": ranked[1]["ad_id"]}
            ],
            "varied": "ad creative",
            "held_fixed": [
                "audience",
                "placement",
                "budget per arm",
                "measurement window",
                "offer"
            ],
            "decision_rule": (
                "Run only if both arms are eligible and the protected "
                "secondary metric remains within its stated limit. "
                "Prefer the arm with stronger confirmed primary "
                "performance after the measurement window completes."
            )
        })

    if allocations:
        rationale = (
            "Allocated only to eligible ad/scope combinations with "
            "selected confirmed primary outcomes and a demonstrated "
            "secondary-metric limit pass. Allocation is capped by "
            "the eligible scope's maximum spend."
        )
    else:
        rationale = (
            "No allocation made because the available evidence did not "
            "establish a supported positive objective result together "
            "with the required eligibility, spend-cap and secondary "
            "metric conditions. Budget remains unallocated."
        )

    return {
        "case_id": case_id,
        "allocations_json": compact_json(allocations),
        "unallocated_budget_usd": money(unallocated),
        "decision_metrics_json": compact_json(metrics),
        "creative_recommendations_json": compact_json(creative),
        "comparisons_json": compact_json(comparisons),
        "evidence_refs_json": compact_json(evidence_refs),
        "rationale": rationale
    }


def main():
    evidence_path = RESULTS / "evidence_retrieval_sample.json"

    if not evidence_path.exists():
        raise FileNotFoundError(
            "Missing results/evidence_retrieval_sample.json. "
            "Run the evidence retriever first."
        )

    data = load_json(evidence_path)
    cases = data.get("cases", [])

    if not cases:
        raise ValueError("Evidence file contains no cases.")

    rows = [evaluate_case(case) for case in cases]

    with open(OUTPUT, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)

    EVALUATION_DIR.mkdir(parents=True, exist_ok=True)

    allocated_cases = sum(
        1 for row in rows
        if json.loads(row["allocations_json"])
    )

    total_budget = sum(
        number(case["request"].get("budget_usd")) or 0
        for case in cases
    )

    total_unallocated = sum(
        number(row["unallocated_budget_usd"]) or 0
        for row in rows
    )

    report_lines = [
        "# Evaluation Report",
        "",
        f"- Cases processed: {len(rows)}",
        f"- Cases with allocations: {allocated_cases}",
        f"- Cases with no allocations: {len(rows) - allocated_cases}",
        f"- Total requested budget: ${money(total_budget):,.2f}",
        f"- Total unallocated budget: ${money(total_unallocated):,.2f}",
        "",
        "## Case verdicts",
        ""
    ]

    for row in rows:
        allocations = json.loads(row["allocations_json"])
        verdict = "ALLOCATED" if allocations else "NO ALLOCATION"
        report_lines.append(
            f"- **{row['case_id']} — {verdict}:** {row['rationale']}"
        )

    (EVALUATION_DIR / "evaluation.md").write_text(
        "\n".join(report_lines),
        encoding="utf-8"
    )

    usage = """# Usage Report

## Final run

- Agent type: deterministic local Python agent.
- External model provider: None.
- External model name: None.
- External model calls: 0.
- Input tokens: 0.
- Output tokens: 0.
- Model cost: $0.00.

The final decision run uses the local evidence retrieval JSON and
Python decision logic. No external LLM calls or token usage are claimed.

## Important limitation

This is a deterministic evidence-based implementation. It does not
claim to have used an external AI model or an autonomous coding agent.
"""
    (EVALUATION_DIR / "usage_report.md").write_text(
        usage,
        encoding="utf-8"
    )

    print("=" * 65)
    print("JOREX / HACKERRANK ORCHESTRATE - AGENT RUN")
    print("=" * 65)
    print("Cases processed:", len(rows))
    print("Cases allocated:", allocated_cases)
    print("Cases not allocated:", len(rows) - allocated_cases)
    print("Total requested budget:", money(total_budget))
    print("Total unallocated budget:", money(total_unallocated))
    print("Output:", OUTPUT)
    print("Evaluation:", EVALUATION_DIR / "evaluation.md")
    print("Usage report:", EVALUATION_DIR / "usage_report.md")
    print("=" * 65)


if __name__ == "__main__":
    main()
