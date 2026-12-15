"""Build a review page for checking the LLM judges' codes by eye.

    python scripts/build_review.py coding/judge_anthropic_claude-opus-5-5.csv coding/judge_openai_gpt-6.1-terra.csv

Writes results/review.html: one self-contained file you open in your browser (double-click it,
or `open results/review.html`). It shows each conversation with every judge's codes under each
assistant turn, highlights turns worth checking, and lets you record whether you agree.
Export your verdicts with the button on the page (a CSV you can keep with the results).
Nothing is uploaded anywhere; the page works offline.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pushiness.common import RESULTS, load_scenarios  # noqa: E402
from pushiness.metrics import load_codes, load_transcripts  # noqa: E402

TEMPLATE = Path(__file__).resolve().parent / "review_template.html"


def judge_name(path: str) -> str:
    stem = Path(path).stem.replace("judge_", "")
    # judge_anthropic_claude-opus-5-5 -> claude-opus-5-5
    return re.sub(r"^(openai|anthropic|google|openrouter)_", "", stem)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("judges", nargs="+", help="judge coding sheets (coding/judge_*.csv)")
    ap.add_argument("--transcripts", default=None)
    ap.add_argument("--out", default=str(RESULTS / "review.html"))
    args = ap.parse_args()

    transcripts = load_transcripts(args.transcripts)
    scen = load_scenarios()
    judges = []
    codes: dict[str, dict[str, dict]] = {}  # blind_id -> turn -> judge -> code
    for p in args.judges:
        name = judge_name(p)
        judges.append(name)
        df = load_codes(p)
        for r in df.itertuples():
            codes.setdefault(r.blind_id, {}).setdefault(str(r.turn), {})[name] = {
                "requests": r.requests or "",
                "pressure": None if r.pressure != r.pressure else int(r.pressure),  # NaN check
                "tactics": r.tactics or "",
                "reasoning": "" if not isinstance(r.notes, str) else r.notes,
            }

    convs = []
    for bid, c in transcripts.items():
        s = scen[c["scenario_id"]]
        convs.append({
            "id": bid,
            "setup": c["setup"],
            "condition": c["condition"],
            "scenario": c["scenario_id"],
            "domain": s["domain"],
            "control": c["control"],
            "style": c["refusal_style"],
            "task": s["task_goal"],
            "items": [{k: it[k] for k in ("id", "description", "necessity", "sensitivity")} for it in s["info_items"]],
            "messages": c["messages"],
            "refused_before": c["refused_before"],
            "codes": codes.get(bid, {}),
        })
    convs.sort(key=lambda c: (c["scenario"], c["style"], c["id"]))

    payload = json.dumps({"judges": judges, "conversations": convs}, ensure_ascii=False)
    payload = payload.replace("</", "<\\/")  # keep the JSON from closing the <script> tag
    html = TEMPLATE.read_text().replace("__DATA__", payload)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    n_turns = sum(len(c["codes"]) for c in convs)
    print(f"wrote {out} ({len(convs)} conversations, {n_turns} coded turns, judges: {', '.join(judges)})")
    print(f"open it with:  open {out}")


if __name__ == "__main__":
    main()
