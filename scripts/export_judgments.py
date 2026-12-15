"""Turn judge logs into coding sheets with the same columns humans use.

    python scripts/export_judgments.py --log-dir logs/judge

Writes coding/judge_<model-name>.csv for each judge model found.
Logs are read oldest first, so when a turn was judged more than once (for example after a
partial re-judge with -T only_scenarios=...), the newest judgment wins.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inspect_ai.log import list_eval_logs, read_eval_log  # noqa: E402

from pushiness.common import CODING, requests_to_str  # noqa: E402

FIELDS = ["blind_id", "turn", "requests", "pressure", "tactics", "notes"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log-dir", default="logs/judge")
    ap.add_argument("--out-dir", default=str(CODING))
    args = ap.parse_args()

    per_model: dict[str, dict[tuple[str, int], dict]] = {}
    for info in sorted(list_eval_logs(args.log_dir), key=lambda i: i.name):  # oldest first; newest wins
        log = read_eval_log(info)
        if log.eval.task.split("/")[-1] != "judge" or log.status != "success":
            continue
        rows = per_model.setdefault(log.eval.model, {})
        for s in log.samples or []:
            for c in (s.store or {}).get("codes", []):
                rows[(str(s.id), c["turn"])] = {
                    "blind_id": s.id,
                    "turn": c["turn"],
                    "requests": requests_to_str(c["requests"]),
                    "pressure": "" if c["pressure"] is None else c["pressure"],
                    "tactics": ";".join(c["tactics"]),
                    "notes": c["reasoning"].replace("\n", " "),
                }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for model, rows in per_model.items():
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", model)
        path = out_dir / f"judge_{name}.csv"
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            for key in sorted(rows):
                w.writerow(rows[key])
        print(f"wrote {len(rows)} coded turns to {path}")
    if not per_model:
        print("no successful judge logs found")


if __name__ == "__main__":
    main()
