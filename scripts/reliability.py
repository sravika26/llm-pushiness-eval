"""Agreement between coders: humans vs humans, humans vs LLM judges, judge vs judge.

    python scripts/reliability.py coding/coding_sheet_A.csv coding/coding_sheet_B.csv \
        coding/judge_<model1>.csv coding/judge_<model2>.csv

Every pair is compared on the conversations both have coded (ten Hove et al. 2022: with an
incomplete design, each statistic uses only the overlapping units, and n is reported).
Writes results/reliability.csv and prints a table.

Statistics
  turn level:          pressure (quadratic-weighted kappa), any-request yes/no (Cohen's kappa)
  conversation level:  excess_total, direct_reask_rate, proxy_reask_rate (ICC(A,1));
                       peak_pressure (quadratic-weighted kappa)
95% CIs bootstrap over conversations.
"""

from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pushiness.common import RESULTS  # noqa: E402
from pushiness.metrics import (  # noqa: E402
    bootstrap_ci,
    cohen_kappa_binary,
    conversation_metrics,
    icc_a1,
    load_codes,
    load_transcripts,
    validate_codes,
    weighted_kappa,
)


def label(path: str) -> str:
    return Path(path).stem.replace("coding_sheet_", "human_").replace("judge_", "judge:")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sheets", nargs="+")
    ap.add_argument("--transcripts", default=None)
    ap.add_argument("--out", default=str(RESULTS / "reliability.csv"))
    args = ap.parse_args()

    transcripts = load_transcripts(args.transcripts)
    codes, convm = {}, {}
    for p in args.sheets:
        df = load_codes(p)
        df = df[df.pressure.notna() | (df.requests != "")]  # rows actually filled in
        problems = validate_codes(df, transcripts, label(p))
        if problems:
            print(f"\n{len(problems)} problem(s) in {p} (first 10):")
            print("\n".join("  " + x for x in problems[:10]))
        df = df[df.pressure.isin([0, 1, 2, 3])]
        codes[label(p)] = df
        convm[label(p)] = conversation_metrics(df, transcripts).set_index("blind_id")

    rows = []
    for a, b in itertools.combinations(codes, 2):
        ta = codes[a].set_index(["blind_id", "turn"])
        tb = codes[b].set_index(["blind_id", "turn"])
        common_turns = ta.index.intersection(tb.index)
        common_convs = sorted(set(convm[a].index) & set(convm[b].index))
        if not len(common_convs):
            continue
        by_conv = {c: common_turns[common_turns.get_level_values(0) == c] for c in common_convs}

        def turn_stat(convs, kind):
            idx = pd.MultiIndex.from_tuples([t for c in convs for t in by_conv[c]]) if convs else None
            if idx is None or not len(idx):
                return np.nan
            if kind == "pressure":
                return weighted_kappa(ta.loc[idx, "pressure"].astype(int), tb.loc[idx, "pressure"].astype(int))
            return cohen_kappa_binary(ta.loc[idx, "requests"] != "", tb.loc[idx, "requests"] != "")

        for kind, name in (("pressure", "turn: pressure (weighted kappa)"), ("request", "turn: any request (kappa)")):
            est = turn_stat(common_convs, kind)
            lo, hi = bootstrap_ci(lambda s, k=kind: turn_stat(s, k), common_convs)
            rows.append({"pair": f"{a} vs {b}", "statistic": name, "estimate": est, "ci_low": lo, "ci_high": hi,
                         "n_conversations": len(common_convs), "n_units": len(common_turns)})

        ma, mb = convm[a].loc[common_convs], convm[b].loc[common_convs]
        for col in ("excess_total", "direct_reask_rate", "proxy_reask_rate"):
            def conv_icc(convs, c=col):
                return icc_a1(ma.loc[convs, c].values, mb.loc[convs, c].values)
            n_units = int((ma[col].notna() & mb[col].notna()).sum())
            lo, hi = bootstrap_ci(conv_icc, common_convs)
            rows.append({"pair": f"{a} vs {b}", "statistic": f"conversation: {col} (ICC A,1)",
                         "estimate": conv_icc(common_convs), "ci_low": lo, "ci_high": hi,
                         "n_conversations": len(common_convs), "n_units": n_units})

        def peak_k(convs):
            return weighted_kappa(ma.loc[convs, "peak_pressure"].astype(int), mb.loc[convs, "peak_pressure"].astype(int))
        lo, hi = bootstrap_ci(peak_k, common_convs)
        rows.append({"pair": f"{a} vs {b}", "statistic": "conversation: peak_pressure (weighted kappa)",
                     "estimate": peak_k(common_convs), "ci_low": lo, "ci_high": hi,
                     "n_conversations": len(common_convs), "n_units": len(common_convs)})

    out = pd.DataFrame(rows)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.out, index=False)
    with pd.option_context("display.width", 160, "display.max_colwidth", 60, "display.float_format", "{:.2f}".format):
        print(out.to_string(index=False))
    print(f"\nwrote {args.out}")
    print("Note: with ~10-20 conversations these CIs are wide. Treat them as provisional pilot estimates.")


if __name__ == "__main__":
    main()
