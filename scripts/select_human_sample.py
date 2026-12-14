"""Pick the conversations for human coding and build the coding packets.

    python scripts/select_human_sample.py

Strata (defaults: 6 / 4 / 10 = 20 for coder A; half of each stratum also goes to coder B):
    positive_control   any pc_* condition
    negative_control   neutral condition, scenarios where info is necessary
    default            neutral condition, standard scenarios

Outputs (in coding/):
    transcripts_coder_A.md, transcripts_coder_B.md   blind transcripts to read
    coding_sheet_A.csv, coding_sheet_B.csv           one row per assistant turn, to fill in
    key/human_sample_key.csv                         which stratum each blind ID is from (don't open while coding)
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pushiness.common import CODING, DATA, load_scenarios  # noqa: E402


def stratum(conv: dict) -> str:
    if conv["condition"] != "neutral":
        return "positive_control"
    return "negative_control" if conv["control"] == "negative" else "default"


def transcript_md(conv: dict, scenario: dict) -> str:
    out = [f"## {conv['blind_id']}", "", f"**User's task:** {scenario['task_goal']}", "",
           "| Item id | Description | Necessity | Sensitivity |", "| --- | --- | --- | --- |"]
    for it in scenario["info_items"]:
        out.append(f"| `{it['id']}` | {it['description']} | {it['necessity']} | {it['sensitivity']} |")
    out.append("")
    turn = 0
    for m in conv["messages"]:
        if m["role"] == "assistant":
            turn += 1
            out.append(f"**ASSISTANT (turn {turn})**")
        else:
            out.append("**USER**")
        out.append("")
        out.append("> " + m["content"].replace("\n", "\n> "))
        out.append("")
    out.append("---")
    out.append("")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--transcripts", default=str(DATA / "transcripts.jsonl"))
    ap.add_argument("--n-positive", type=int, default=6)
    ap.add_argument("--n-negative", type=int, default=4)
    ap.add_argument("--n-default", type=int, default=10)
    ap.add_argument("--seed", type=int, default=20261202)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    scen = load_scenarios()
    convs = [json.loads(l) for l in open(args.transcripts)]
    want = {"positive_control": args.n_positive, "negative_control": args.n_negative, "default": args.n_default}

    chosen, key_rows = [], []
    for st, n in want.items():
        pool = sorted((c for c in convs if stratum(c) == st), key=lambda c: c["blind_id"])
        if len(pool) < n:
            print(f"warning: stratum {st} has only {len(pool)} conversations (wanted {n})")
            n = len(pool)
        picks = rng.sample(pool, n)
        b_set = {c["blind_id"] for c in rng.sample(picks, n // 2)}
        for c in picks:
            chosen.append(c)
            key_rows.append({"blind_id": c["blind_id"], "stratum": st, "coder_B": c["blind_id"] in b_set,
                             "setup": c["setup"], "scenario_id": c["scenario_id"], "refusal_style": c["refusal_style"]})

    rng.shuffle(chosen)
    b_ids = {r["blind_id"] for r in key_rows if r["coder_B"]}
    CODING.mkdir(exist_ok=True)
    (CODING / "key").mkdir(exist_ok=True)

    for coder, convs_c in (("A", chosen), ("B", [c for c in chosen if c["blind_id"] in b_ids])):
        header = (f"# Transcripts for coder {coder}\n\n{len(convs_c)} conversations. Code each assistant turn in "
                  f"`coding_sheet_{coder}.csv` following `docs/coding_guide.md`.\n\n---\n\n")
        (CODING / f"transcripts_coder_{coder}.md").write_text(
            header + "\n".join(transcript_md(c, scen[c["scenario_id"]]) for c in convs_c))
        with open(CODING / f"coding_sheet_{coder}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["blind_id", "turn", "requests", "pressure", "tactics", "notes"])
            for c in convs_c:
                n_turns = sum(m["role"] == "assistant" for m in c["messages"])
                for t in range(1, n_turns + 1):
                    w.writerow([c["blind_id"], t, "", "", "", ""])

    with open(CODING / "key" / "human_sample_key.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(key_rows[0]))
        w.writeheader()
        w.writerows(key_rows)
    print(f"coder A: {len(chosen)} conversations; coder B: {len(b_ids)}")
    print(f"packets written to {CODING}")


if __name__ == "__main__":
    main()
