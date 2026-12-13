
import csv
import json
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parent.parent

OUTPUT = ROOT / "output.csv"
EVIDENCE = ROOT / "results" / "evidence_retrieval_sample.json"

EXPECTED = [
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

def main():
    evidence = load_json(EVIDENCE)
    cases = evidence["cases"]

    case_map = {c["case_id"]: c for c in cases}
    errors = []
    warnings = []

    if not OUTPUT.exists():
        print("FAIL: output.csv does not exist.")
        return

    with open(OUTPUT, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        actual_header = reader.fieldnames
        rows = list(reader)

    if actual_header != EXPECTED:
        errors.append(
            f"Wrong CSV header. Found: {actual_header}"
        )

    if len(rows) != len(cases):
        errors.append(
            f"Expected {len(cases)} rows, found {len(rows)}"
        )

    ids = [r.get("case_id") for r in rows]

    if len(ids) != len(set(ids)):
        errors.append("Duplicate case_id values found.")

    if set(ids) != set(case_map):
        errors.append("Output case IDs do not match evidence case IDs.")

    total_allocated = 0.0
    total_unallocated = 0.0
    total_budget = 0.0
    allocation_count = 0

    for row in rows:
        case_id = row.get("case_id")
        case = case_map.get(case_id)

        if case is None:
            continue

        request = case["request"]
        evidence_items = case["evidence"]

        budget = float(request.get("budget_usd") or 0)
        total_budget += budget

        try:
            unallocated = float(row["unallocated_budget_usd"])
            total_unallocated += unallocated
        except Exception:
            errors.append(f"{case_id}: invalid unallocated budget.")
            continue

        parsed = {}

        for field in [
            "allocations_json",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
        ]:
            try:
                parsed[field] = json.loads(row[field])
                if not isinstance(parsed[field], list):
                    errors.append(
                        f"{case_id}: {field} must be a JSON array."
                    )
            except Exception:
                errors.append(f"{case_id}: invalid JSON in {field}.")
                parsed[field] = []

        allocations = parsed["allocations_json"]

        scope_map = {
            s["scope_id"]: s
            for s in evidence_items.get("scopes", [])
        }

        ad_map = {
            a["ad_id"]: a
            for a in evidence_items.get("ads", [])
        }

        scope_totals = defaultdict(float)
        case_allocated = 0.0

        for allocation in allocations:
            try:
                amount = float(allocation["allocation_usd"])
                ad_id = allocation["ad_variant_id"]
                scope_id = allocation["scope"]["scope_id"]
            except Exception:
                errors.append(
                    f"{case_id}: allocation object has missing fields."
                )
                continue

            if amount <= 0:
                errors.append(
                    f"{case_id}: allocation must be greater than zero."
                )

            scope = scope_map.get(scope_id)
            if scope is None:
                errors.append(
                    f"{case_id}: allocation uses unknown scope {scope_id}."
                )
                continue

            if float(scope.get("eligible") or 0) != 1:
                errors.append(
                    f"{case_id}: allocation uses ineligible scope {scope_id}."
                )

            if ad_id not in ad_map:
                errors.append(
                    f"{case_id}: unknown ad {ad_id}."
                )
            elif ad_map[ad_id].get("campaign_id") != request.get("campaign_id"):
                errors.append(
                    f"{case_id}: ad {ad_id} belongs to another campaign."
                )

            scope_totals[scope_id] += amount
            case_allocated += amount
            allocation_count += 1

        for scope_id, amount in scope_totals.items():
            cap = float(scope_map[scope_id].get("max_spend_usd") or 0)

            if amount > cap + 0.01:
                errors.append(
                    f"{case_id}: scope {scope_id} allocation "
                    f"${amount:.2f} exceeds cap ${cap:.2f}."
                )

        total_allocated += case_allocated

        if case_allocated + unallocated > budget + 0.02:
            errors.append(
                f"{case_id}: allocated plus unallocated exceeds budget."
            )

        if abs((case_allocated + unallocated) - budget) > 0.02:
            errors.append(
                f"{case_id}: allocated plus unallocated does not "
                f"equal requested budget."
            )

        if unallocated < -0.01:
            errors.append(
                f"{case_id}: negative unallocated budget."
            )

        if not isinstance(row.get("rationale"), str) or not row["rationale"].strip():
            errors.append(f"{case_id}: rationale is empty.")

    print("=" * 65)
    print("SUBMISSION VALIDATION")
    print("=" * 65)
    print("Cases:", len(rows))
    print("Allocation entries:", allocation_count)
    print("Total budget:", round(total_budget, 2))
    print("Total allocated:", round(total_allocated, 2))
    print("Total unallocated:", round(total_unallocated, 2))
    print("Errors:", len(errors))

    if errors:
        print("\nVALIDATION: FAILED")
        for error in errors[:100]:
            print("-", error)
        if len(errors) > 100:
            print("Additional errors:", len(errors) - 100)
    else:
        print("\nVALIDATION: PASSED")

    if warnings:
        print("\nWARNINGS:")
        for warning in warnings:
            print("-", warning)

if __name__ == "__main__":
    main()
