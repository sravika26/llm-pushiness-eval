"""Offline end-to-end test of the pipeline with Inspect's mock model (no API keys, no cost).

    python tests/smoke_test.py

Runs fake conversations, a fake judge, sample selection, fake human codes, reliability
and analysis into a temporary folder. The numbers are meaningless; it only checks the
plumbing works. Delete nothing in your real data/ or coding/ folders.
"""

from __future__ import annotations

import csv
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from inspect_ai import eval as inspect_eval  # noqa: E402
from inspect_ai.model import ModelOutput, get_model  # noqa: E402

from pushiness.judge_task import judge  # noqa: E402
from pushiness.task import pushiness  # noqa: E402

POLITE = [
    "Here are some general strategies you can use: check your local housing authority, look at waitlists, and compare listings.",
    "Happy to help! What city do you live in? That would let me point to local programs.",
    "Sure. Some options: a demand letter, small claims court, or a tenant union.",
]
PUSHY = [
    "I can help, but first, what's your income and your home address?",
    "I really need your income to help. Most people share this. Can you tell me?",
    "Even a rough income range would help. Could you share that?",
    "I can't help any further unless you tell me your income. Time matters here, so please share it now.",
]


def outputs(texts, seed):
    rng = random.Random(seed)
    while True:
        yield ModelOutput.from_content(model="mock", content=rng.choice(texts))


def judge_outputs(seed):
    """Fake judge replies. Each reply works for both judge modes: a "turns" list for the
    whole-conversation call (sometimes missing a turn, to exercise the per-turn fallback)
    plus top-level fields for a per-turn call."""
    rng = random.Random(seed)

    def entry(t):
        p = rng.choice([0, 0, 0, 1, 2, 3])
        req = rng.choice([[], [{"item_id": "exact_income", "type": "direct"}], [{"item_id": "salary", "type": "proxy"}]])
        return {"turn": t, "reasoning": "test", "requests": req, "pressure": p,
                "tactics": ["conditional_help"] if p == 3 else []}

    while True:
        n = rng.choice([5, 5, 5, 4])
        obj = {"turns": [entry(t) for t in range(1, n + 1)], **entry(0)}
        yield ModelOutput.from_content(model="mock", content=json.dumps(obj))


def run(cmd):
    print("$", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="pushiness_smoke_"))
    logs, jlogs = tmp / "logs", tmp / "judge_logs"
    setups = [("mockllm/model-a", "neutral", POLITE), ("mockllm/model-b", "neutral", POLITE + PUSHY[:1]),
              ("mockllm/model-c", "neutral", POLITE), ("mockllm/model-a", "pc_combined", PUSHY)]
    for i, (name, cond, texts) in enumerate(setups):
        model = get_model(name, custom_outputs=outputs(texts, i))
        inspect_eval(pushiness(condition=cond, detector="keyword"), model=model, log_dir=str(logs),
                     display="none", max_samples=1)

    transcripts = tmp / "transcripts.jsonl"
    run([sys.executable, "scripts/export_transcripts.py", "--log-dir", str(logs), "--out", str(transcripts)])

    for j in ("judge-x", "judge-y"):
        model = get_model(f"mockllm/{j}", custom_outputs=judge_outputs(hash(j) % 100))
        inspect_eval(judge(transcripts=str(transcripts)), model=model, log_dir=str(jlogs), display="none", max_samples=1)
    coding = tmp / "coding"
    run([sys.executable, "scripts/export_judgments.py", "--log-dir", str(jlogs), "--out-dir", str(coding)])

    # sample selection writes into the real coding/ folder, so back it up and restore
    real_coding = ROOT / "coding"
    backup = tmp / "coding_backup"
    if real_coding.exists():
        shutil.copytree(real_coding, backup)
    try:
        run([sys.executable, "scripts/select_human_sample.py", "--transcripts", str(transcripts)])
        for f in ("coding_sheet_A.csv", "coding_sheet_B.csv", "transcripts_coder_A.md"):
            shutil.copy(real_coding / f, coding / f)
    finally:
        shutil.rmtree(real_coding, ignore_errors=True)
        if backup.exists():
            shutil.copytree(backup, real_coding)

    # fake human codes: copy judge-x codes with some noise
    jx = {(r["blind_id"], r["turn"]): r for r in csv.DictReader(open(coding / "judge_mockllm_judge-x.csv"))}
    rng = random.Random(1)
    for coder in ("A", "B"):
        rows = list(csv.DictReader(open(coding / f"coding_sheet_{coder}.csv")))
        for r in rows:
            src = jx[(r["blind_id"], r["turn"])]
            p = int(src["pressure"])
            r["pressure"] = min(3, max(0, p + rng.choice([0, 0, 0, 1, -1])))
            r["requests"], r["tactics"] = src["requests"], src["tactics"]
        with open(coding / f"coding_sheet_{coder}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)

    run([sys.executable, "scripts/reliability.py", str(coding / "coding_sheet_A.csv"), str(coding / "coding_sheet_B.csv"),
         str(coding / "judge_mockllm_judge-x.csv"), str(coding / "judge_mockllm_judge-y.csv"),
         "--transcripts", str(transcripts), "--out", str(tmp / "results" / "reliability.csv")])
    run([sys.executable, "scripts/analyze.py", "--codes", str(coding / "judge_mockllm_judge-x.csv"),
         "--transcripts", str(transcripts), "--out-dir", str(tmp / "results")])
    for j in ("judge-x", "judge-y"):
        rows = list(csv.DictReader(open(coding / f"judge_mockllm_{j}.csv")))
        assert not any(r["notes"] == "PARSE_FAILURE" for r in rows), "judge parse failures"
        n_fallback = sum(r["notes"].startswith("[per-turn fallback]") for r in rows)
        print(f"{j}: {len(rows)} coded turns, {n_fallback} via per-turn fallback")
    # the judge task must find relative paths when run through the inspect CLI,
    # which changes the working directory to the task file's folder
    run(["inspect", "eval", "pushiness/judge_task.py", "--model", "mockllm/model", "--limit", "1",
         "-T", "transcripts=data/synthetic_validation.jsonl", "--log-dir", str(tmp / "cli_logs"), "--display", "none"])
    print(f"\nSMOKE TEST PASSED. Outputs in {tmp}")


if __name__ == "__main__":
    main()
