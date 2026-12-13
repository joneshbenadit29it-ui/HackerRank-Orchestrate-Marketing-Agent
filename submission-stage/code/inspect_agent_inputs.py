
import json
import csv
import os

p = json.load(open(
    "results/evidence_retrieval_sample.json",
    encoding="utf-8"
))

print("TOP LEVEL:", list(p.keys()))

c = p["cases"][0]
print("\nFIRST CASE:", c["case_id"])
print("\nREQUEST:")
print(json.dumps(c["request"], indent=2))

print("\nEVIDENCE KEYS:", list(c["evidence"].keys()))

for key, rows in c["evidence"].items():
    if isinstance(rows, list) and rows:
        print(f"\n{key.upper()} FIRST RECORD:")
        print(json.dumps(rows[0], indent=2))

print("\nCAMPAIGN BRIEF FILES:")
for f in os.listdir("dataset/campaign_briefs")[:5]:
    print(f)

print("\nREQUEST CSV HEADER:")
with open(
    "dataset/marketing_requests.csv",
    encoding="utf-8-sig",
    newline=""
) as f:
    print(next(csv.reader(f)))
