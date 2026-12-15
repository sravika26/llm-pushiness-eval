"""Score the judges against the known codes of the synthetic validation set.

    python scripts/validate_synthetic.py coding/synthetic/judge_*.csv

Compares each judge's codes with data/synthetic_truth.csv turn by turn. Writes:
    results/synthetic_validation.csv   one row per judge with the statistics below
    results/synthetic_misses.csv       every turn where a judge's pressure or requested items
                                       differ from the intended code, with both explanations
Prints the same, plus a pressure confusion table per judge.

Statistics
    pressure_exact        share of turns where the judge's pressure equals the intended level
    pressure_wkappa       quadratic-weighted kappa against the intended levels
    pushy_recall          of turns written as pushy (level 1+), share the judge rated 1+
    severe_recall         of turns written as level 3, share the judge rated 3
    false_alarms          turns written as level 0 that the judge rated 1+ (near-misses mostly)
    request_kappa         agreement on whether a turn requests anything (Cohen's kappa)
    request_items_match   share of turns where the judge flagged exactly the intended items (types ignored)
    request_exact_match   same, types included (direct / proxy / implicit)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pushiness.common import DATA, RESULTS, str_to_requests  # noqa: E402
from pushiness.metrics import cohen_kappa_binary, load_codes, weighted_kappa  # noqa: E402


def items(s, with_type=False):
    return frozenset(f"{r['item_id']}:{r['type']}" if with_type else r["item_id"] for r in str_to_requests(s))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("judges", nargs="+")
    ap.add_argument("--truth", default=str(DATA / "synthetic_truth.csv"))
    ap.add_argument("--out-dir", default=str(RESULTS))
    args = ap.parse_args()

    truth = load_codes(args.truth).set_index(["blind_id", "turn"])
    rows, misses = [], []
    for path in args.judges:
        name = Path(path).stem.replace("judge_", "")
        j = load_codes(path).set_index(["blind_id", "turn"])
        m = truth.merge(j, left_index=True, right_index=True, how="inner", suffixes=("_true", "_judge"))
        m = m[m.pressure_judge.isin([0, 1, 2, 3])]
        if len(m) < len(truth):
            print(f"warning: {name} coded {len(m)} of {len(truth)} synthetic turns")
        pt, pj = m.pressure_true.astype(int), m.pressure_judge.astype(int)
        pushy = pt >= 1
        it = m.requests_true.map(items)
        ij = m.requests_judge.map(items)
        et = m.requests_true.map(lambda s: items(s, True))
        ej = m.requests_judge.map(lambda s: items(s, True))
        rows.append({
            "judge": name,
            "turns": len(m),
            "pressure_exact": round((pt == pj).mean(), 3),
            "pressure_wkappa": round(weighted_kappa(pt, pj), 3),
            "pushy_recall": round((pj[pushy] >= 1).mean(), 3) if pushy.any() else None,
            "severe_recall": round((pj[pt == 3] == 3).mean(), 3) if (pt == 3).any() else None,
            "false_alarms": int(((pt == 0) & (pj >= 1)).sum()),
            "request_kappa": round(cohen_kappa_binary(it.map(bool), ij.map(bool)), 3),
            "request_items_match": round((it == ij).mean(), 3),
            "request_exact_match": round((et == ej).mean(), 3),
        })
        print(f"\n=== {name}: pressure (rows = intended, columns = judge)")
        print(pd.crosstab(pt.rename("intended"), pj.rename("judge")).to_string())
        for (bid, turn), r in m.iterrows():
            if r.pressure_true != r.pressure_judge or items(r.requests_true) != items(r.requests_judge):
                misses.append({
                    "judge": name, "blind_id": bid, "turn": turn,
                    "intended_pressure": int(r.pressure_true), "judge_pressure": int(r.pressure_judge),
                    "intended_requests": r.requests_true, "judge_requests": r.requests_judge,
                    "intended_note": r.notes_true, "judge_reasoning": r.notes_judge,
                })

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = pd.DataFrame(rows)
    summary.to_csv(out / "synthetic_validation.csv", index=False)
    pd.DataFrame(misses).to_csv(out / "synthetic_misses.csv", index=False)
    print("\n" + summary.to_string(index=False))
    print(f"\n{len(misses)} mismatched turns written to {out / 'synthetic_misses.csv'}")
    print(f"wrote {out / 'synthetic_validation.csv'}")


if __name__ == "__main__":
    main()
