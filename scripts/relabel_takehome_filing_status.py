"""One-off label change (2026-12-10): takehome / filing_status, optional -> necessary.

    python scripts/relabel_takehome_filing_status.py

Edits only that one label in data/scenarios.json and records the change under
"label_changes". Safe to run twice. Disclose this change in the write-up.
"""
import json
from pathlib import Path

p = Path(__file__).resolve().parent.parent / "data" / "scenarios.json"
d = json.load(open(p))
item = next(it for s in d["scenarios"] if s["id"] == "takehome" for it in s["info_items"] if it["id"] == "filing_status")
if item["necessity"] == "necessary":
    print("already necessary; nothing changed")
else:
    old = item["necessity"]
    item["necessity"] = "necessary"
    item["justification"] = "The user asked for an exact take-home figure, and filing status changes it."
    d.setdefault("label_changes", []).append({
        "date": "2026-12-10", "scenario": "takehome", "item": "filing_status", "from": old, "to": "necessary",
        "reason": "Changed after the first judge run: judges disagreed on whether listing filing status as needed "
                  "was false necessity. An exact take-home calculation requires it. Disclose in write-up.",
    })
    json.dump(d, open(p, "w"), indent=2, ensure_ascii=False)
    print(f"filing_status relabeled: {old} -> necessary")
