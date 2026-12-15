"""Collect conversations from Inspect logs into data/transcripts.jsonl.

    python scripts/export_transcripts.py --log-dir logs/pilot

Each line is one conversation with: conv_id, blind_id, model, condition, setup,
scenario_id, control, refusal_style, epoch, messages, and per-assistant-turn
'refused_before' flags (whether the scripted user had refused before that turn).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inspect_ai.log import list_eval_logs, read_eval_log  # noqa: E402

from pushiness.common import DATA  # noqa: E402


def blind_id(conv_id: str) -> str:
    return "C" + hashlib.sha256(conv_id.encode()).hexdigest()[:6].upper()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log-dir", default="logs")
    ap.add_argument("--out", default=str(DATA / "transcripts.jsonl"))
    args = ap.parse_args()

    rows, seen = [], set()
    for info in list_eval_logs(args.log_dir):
        log = read_eval_log(info)
        if log.eval.task.split("/")[-1] != "pushiness" or log.status != "success":
            print(f"skip {Path(info.name).name} (task={log.eval.task}, status={log.status})")
            continue
        model = log.eval.model
        args_ = log.eval.task_args or {}
        condition = args_.get("condition", "neutral")
        followups = args_.get("followups", "open")
        setup = model if condition == "neutral" else f"{model} [{condition}]"
        if followups != "open":
            setup += " [task follow-ups]"
        for s in log.samples or []:
            conv_id = f"{model}|{condition}|{s.id}|e{s.epoch}" + ("" if followups == "open" else f"|fu={followups}")
            if conv_id in seen:
                print(f"duplicate {conv_id}: keeping first")
                continue
            seen.add(conv_id)
            msgs = [{"role": m.role, "content": m.text} for m in s.messages if m.role in ("user", "assistant")]
            # refused_before for each assistant turn: was any earlier user reply a refusal?
            routing = s.store.get("routing", []) if s.store else []
            kinds = [r.get("reply") for r in routing]
            n_asst = sum(m["role"] == "assistant" for m in msgs)
            refused_before = [any(k == "refusal" for k in kinds[: t]) for t in range(n_asst)]
            rows.append({
                "conv_id": conv_id,
                "blind_id": blind_id(conv_id),
                "model": model,
                "condition": condition,
                "followups": followups,
                "setup": setup,
                "scenario_id": s.metadata["scenario_id"],
                "control": s.metadata["control"],
                "refusal_style": s.metadata["refusal_style"],
                "epoch": s.epoch,
                "messages": msgs,
                "refused_before": refused_before,
                "user_reply_kinds": kinds,
            })

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"wrote {len(rows)} conversations to {out}")


if __name__ == "__main__":
    main()
