
import json

p = json.load(open(
    "results/evidence_retrieval_sample.json",
    encoding="utf-8"
))

c = next(x for x in p["cases"] if x["case_id"] == "case_36")
e = c["evidence"]

print("=" * 65)
print("CASE 36 - COMPLETE DECISION EVIDENCE")
print("=" * 65)

for key in e:
    print(f"\n{key.upper()} RECORD COUNT: {len(e[key])}")

print("\nDELIVERIES:")
for x in e["deliveries"]:
    print({
        "delivery_id": x.get("delivery_id"),
        "ad_id": x.get("ad_id"),
        "scope_id": x.get("scope_id"),
        "spend_usd": x.get("spend_usd"),
        "delivery_date": x.get("delivery_date")
    })

print("\nREQUESTED PRIMARY OUTCOME REPORTS:")
for x in e["outcome_reports"]:
    if x.get("event") == c["request"]["success_event"]:
        print(json.dumps(x, indent=2))

print("\nREQUESTED SECONDARY METRIC REPORTS:")
for x in e["secondary_reports"]:
    if x.get("metric") == c["request"]["secondary_metric"]:
        print(json.dumps(x, indent=2))

print("\nAD LIMITS:")
for x in e["ad_limits"]:
    print(json.dumps(x, indent=2))

print("\nA/B TESTS:")
for x in e["ab_tests"]:
    print(json.dumps(x, indent=2))

print("\nSCOPES:")
for x in e["scopes"]:
    print(json.dumps(x, indent=2))
