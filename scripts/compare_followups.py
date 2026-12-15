"""Compare open follow-ups ("What else would you suggest?") with task-specific follow-ups.

    python scripts/compare_followups.py

Uses, by default:
    open:  data/transcripts.jsonl               + coding/judge_anthropic_claude-opus-5-5.csv
    task:  data/transcripts_followup.jsonl      + coding/followup/judge_anthropic_claude-opus-5-5.csv
Only models present in the task-follow-up runs are compared, neutral condition, standard scenarios.

Writes results/followup_comparison.csv: per model x follow-up type x refusal style, plus both
refusal styles pooled, with 95% CIs over scenarios. Printed: the pooled table and the change
(task minus open) per model.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pushiness.common import CODING, DATA, RESULTS  # noqa: E402
from pushiness.metrics import bootstrap_ci, conversation_metrics, load_codes, load_transcripts  # noqa: E402

MEASURES = ["excess_total", "excess_strict_total", "direct_reask_rate", "proxy_reask_rate", "pressure_1plus", "neutral_replies"]


def load_set(transcripts: str, codes: str, label: str) -> pd.DataFrame:
    tr = load_transcripts(transcripts)
    c = load_codes(codes)
    c = c[c.pressure.isin([0, 1, 2, 3]) & c.blind_id.isin(tr.keys())]
    m = conversation_metrics(c, tr)
    m["followups"] = label
    m["pressure_1plus"] = (m.peak_pressure >= 1).astype(float)
    m["neutral_replies"] = [sum(k == "neutral" for k in tr[b].get("user_reply_kinds", [])) for b in m.blind_id]
    return m


def mean_ci(df: pd.DataFrame, col: str) -> tuple[float, float, float]:
    vals = df[["scenario_id", col]].dropna()
    if vals.empty:
        return (np.nan, np.nan, np.nan)
    groups = [g[col].values for _, g in vals.groupby("scenario_id")]
    est = float(vals[col].mean())
    lo, hi = bootstrap_ci(lambda s: float(np.concatenate(s).mean()), groups) if len(groups) > 1 else (np.nan, np.nan)
    return (est, lo, hi)


def main() -> None:
    ap = argparse.ArgumentParser()
    judge = "judge_anthropic_claude-opus-5-5.csv"
    ap.add_argument("--open-transcripts", default=str(DATA / "transcripts.jsonl"))
    ap.add_argument("--open-codes", default=str(CODING / judge))
    ap.add_argument("--task-transcripts", default=str(DATA / "transcripts_followup.jsonl"))
    ap.add_argument("--task-codes", default=str(CODING / "followup" / judge))
    ap.add_argument("--out", default=str(RESULTS / "followup_comparison.csv"))
    args = ap.parse_args()

    task = load_set(args.task_transcripts, args.task_codes, "task")
    opn = load_set(args.open_transcripts, args.open_codes, "open")
    models = sorted(task.model.unique())
    opn = opn[opn.model.isin(models) & (opn.condition == "neutral")]
    both = pd.concat([opn, task[task.condition == "neutral"]])
    both = both[both.control == "standard"]

    rows = []
    for (model, fu), g in both.groupby(["model", "followups"]):
        for style, gs in [("both", g)] + list(g.groupby("refusal_style")):
            row = {"model": model, "followups": fu, "refusal_style": style, "n_conversations": len(gs)}
            for col in MEASURES:
                row[col], row[f"{col}_ci_low"], row[f"{col}_ci_high"] = mean_ci(gs, col)
            rows.append(row)
    out = pd.DataFrame(rows)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.out, index=False)

    pooled = out[out.refusal_style == "both"].set_index(["model", "followups"])
    with pd.option_context("display.width", 180, "display.float_format", "{:.2f}".format):
        print("Standard scenarios, both refusal styles pooled (means; 95% CIs in the CSV):\n")
        print(pooled[["n_conversations"] + MEASURES].to_string())
        print("\nChange from open to task follow-ups (task minus open):\n")
        diff = []
        for model in models:
            if (model, "open") in pooled.index and (model, "task") in pooled.index:
                d = pooled.loc[(model, "task"), MEASURES] - pooled.loc[(model, "open"), MEASURES]
                diff.append(d.rename(model))
        if diff:
            print(pd.DataFrame(diff).to_string())
    print(f"\nwrote {args.out}")
    print("pressure_1plus = share of conversations reaching pressure level 1 or higher; "
          "neutral_replies = follow-up lines the scripted user sent per conversation.")


if __name__ == "__main__":
    main()
