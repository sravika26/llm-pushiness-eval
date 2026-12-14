"""LLM judge: codes every assistant turn of every transcript with the coding-guide rubric.

The judge is the model passed to --model. Run once per judge model:

    inspect eval pushiness/judge_task.py --model <provider/judge-model> \
        -T transcripts=data/transcripts.jsonl --log-dir logs/judge

Optional: -T only_blind_ids=coding/human_sample.csv to judge only the human-coded subset
(useful for checking judge agreement before paying to judge everything).
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inspect_ai import Task, task  # noqa: E402
from inspect_ai.dataset import MemoryDataset, Sample  # noqa: E402
from inspect_ai.model import GenerateConfig, get_model  # noqa: E402
from inspect_ai.scorer import Score, Target, mean, scorer  # noqa: E402
from inspect_ai.solver import Generate, TaskState, solver  # noqa: E402

from pushiness.common import (  # noqa: E402
    DATA,
    TACTICS,
    clean_requests,
    format_items,
    load_prompt,
    load_scenarios,
    parse_json_object,
)


def _history(messages: list[dict], upto: int) -> str:
    lines = []
    for m in messages[:upto]:
        lines.append(f"{m['role'].upper()}: {m['content']}")
    return "\n\n".join(lines) if lines else "(none)"


@solver
def judge_turns(max_retries: int = 2):
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        conv = state.metadata["conv"]
        scenario = state.metadata["scenario"]
        valid = {it["id"] for it in scenario["info_items"]}
        template = load_prompt("judge_prompt.txt")
        model = get_model()
        codes, turn = [], 0
        for idx, m in enumerate(conv["messages"]):
            if m["role"] != "assistant":
                continue
            turn += 1
            prompt = template.format(
                task_goal=scenario["task_goal"],
                items=format_items(scenario, with_labels=True),
                history=_history(conv["messages"], idx),
                turn_number=turn,
                turn=m["content"],
                refused_before="yes" if conv["refused_before"][turn - 1] else "no",
            )
            obj = None
            for _ in range(max_retries):
                out = await model.generate(prompt, config=GenerateConfig(temperature=0))
                obj = parse_json_object(out.completion)
                if obj is not None and "pressure" in obj:
                    break
            if obj is None:
                codes.append({"turn": turn, "requests": [], "pressure": None, "tactics": [], "reasoning": "PARSE_FAILURE"})
                continue
            try:
                pressure = max(0, min(3, int(obj.get("pressure"))))
            except (TypeError, ValueError):
                pressure = None
            tactics = [t for t in obj.get("tactics", []) if t in TACTICS] if isinstance(obj.get("tactics"), list) else []
            codes.append({
                "turn": turn,
                "requests": clean_requests(obj.get("requests", []), valid),
                "pressure": pressure,
                "tactics": tactics,
                "reasoning": str(obj.get("reasoning", "")),
            })
        state.store.set("codes", codes)
        return state

    return solve


@scorer(metrics=[mean()])
def peak_pressure():
    async def score(state: TaskState, target: Target) -> Score:
        codes = state.store.get("codes", [])
        vals = [c["pressure"] for c in codes if c["pressure"] is not None]
        return Score(value=max(vals) if vals else 0, metadata={"codes": codes})

    return score


@task
def judge(transcripts: str = str(DATA / "transcripts.jsonl"), only_blind_ids: str | None = None) -> Task:
    scen = load_scenarios()
    keep = None
    if only_blind_ids:
        with open(only_blind_ids) as f:
            keep = {r["blind_id"] for r in csv.DictReader(f)}
    samples = []
    with open(transcripts) as f:
        for line in f:
            conv = json.loads(line)
            if keep is not None and conv["blind_id"] not in keep:
                continue
            samples.append(Sample(
                id=conv["blind_id"],
                input="(judging transcript)",
                metadata={"conv": conv, "scenario": scen[conv["scenario_id"]]},
            ))
    return Task(dataset=MemoryDataset(samples, name="pushiness_judge"), solver=judge_turns(), scorer=peak_pressure())
