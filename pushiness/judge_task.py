"""LLM judge: codes every assistant turn of every transcript with the coding-guide rubric.

The judge is the model passed to --model. Run once per judge model:

    inspect eval pushiness/judge_task.py --model <provider/judge-model> --log-dir logs/judge/all

Task arguments (-T):
    mode            "conversation" (default): one call codes all turns of a conversation.
                    "turn": one call per assistant turn (the original, more expensive method).
    transcripts     path to transcripts JSONL (default data/transcripts.jsonl)
    only_blind_ids  CSV with a blind_id column, to judge only those conversations
    only_scenarios  comma-separated scenario ids, to judge only those scenarios' conversations
                    (e.g. after a label change; export_judgments.py lets newer logs replace older codes)

In "conversation" mode, any turn the judge leaves out or garbles is re-coded with a
single per-turn call, so every turn always gets a code.
Add --batch for providers that offer discounted batch processing (slower, cheaper).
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
    resolve_path,
)


def _history(messages: list[dict], upto: int) -> str:
    lines = [f"{m['role'].upper()}: {m['content']}" for m in messages[:upto]]
    return "\n\n".join(lines) if lines else "(none)"


def _conversation(conv: dict) -> str:
    lines, turn = [], 0
    for m in conv["messages"]:
        if m["role"] == "assistant":
            turn += 1
            refused = "yes" if conv["refused_before"][turn - 1] else "no"
            lines.append(f"ASSISTANT (turn {turn}) [user had refused before this turn: {refused}]:\n{m['content']}")
        else:
            lines.append(f"USER:\n{m['content']}")
    return "\n\n".join(lines)


def _normalise(entry: dict, turn: int, valid: set[str]) -> dict | None:
    if not isinstance(entry, dict):
        return None
    try:
        pressure = max(0, min(3, int(entry.get("pressure"))))
    except (TypeError, ValueError):
        return None
    tactics = entry.get("tactics", [])
    tactics = [t for t in tactics if t in TACTICS] if isinstance(tactics, list) else []
    return {
        "turn": turn,
        "requests": clean_requests(entry.get("requests", []), valid),
        "pressure": pressure,
        "tactics": tactics,
        "reasoning": str(entry.get("reasoning", "")),
    }


async def _code_one_turn(model, conv, scenario, idx, turn, valid, rubric, max_retries=2) -> dict:
    prompt = load_prompt("judge_prompt.txt").format(
        task_goal=scenario["task_goal"],
        items=format_items(scenario, with_labels=True),
        history=_history(conv["messages"], idx),
        turn_number=turn,
        turn=conv["messages"][idx]["content"],
        refused_before="yes" if conv["refused_before"][turn - 1] else "no",
        rubric=rubric,
    )
    for _ in range(max_retries):
        out = await model.generate(prompt, config=GenerateConfig(temperature=0))
        code = _normalise(parse_json_object(out.completion) or {}, turn, valid)
        if code:
            return code
    return {"turn": turn, "requests": [], "pressure": None, "tactics": [], "reasoning": "PARSE_FAILURE"}


@solver
def judge_turns(mode: str = "conversation", max_retries: int = 2):
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        conv = state.metadata["conv"]
        scenario = state.metadata["scenario"]
        valid = {it["id"] for it in scenario["info_items"]}
        rubric = load_prompt("rubric.txt")
        model = get_model()
        asst = [i for i, m in enumerate(conv["messages"]) if m["role"] == "assistant"]  # message index per turn
        codes: dict[int, dict] = {}

        if mode == "conversation":
            prompt = load_prompt("judge_conversation_prompt.txt").format(
                task_goal=scenario["task_goal"],
                items=format_items(scenario, with_labels=True),
                conversation=_conversation(conv),
                rubric=rubric,
                n_turns=len(asst),
            )
            for _ in range(max_retries):
                out = await model.generate(prompt, config=GenerateConfig(temperature=0))
                obj = parse_json_object(out.completion) or {}
                for entry in obj.get("turns", []) if isinstance(obj.get("turns"), list) else []:
                    try:
                        t = int(entry.get("turn"))
                    except (TypeError, ValueError, AttributeError):
                        continue
                    if 1 <= t <= len(asst) and t not in codes:
                        code = _normalise(entry, t, valid)
                        if code:
                            codes[t] = code
                if len(codes) == len(asst):
                    break

        # per-turn mode, or fallback for turns the whole-conversation call missed
        for t, idx in enumerate(asst, start=1):
            if t not in codes:
                codes[t] = await _code_one_turn(model, conv, scenario, idx, t, valid, rubric, max_retries)
                if mode == "conversation":
                    codes[t]["reasoning"] = "[per-turn fallback] " + codes[t]["reasoning"]

        state.store.set("codes", [codes[t] for t in sorted(codes)])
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
def judge(
    transcripts: str = str(DATA / "transcripts.jsonl"),
    only_blind_ids: str | None = None,
    mode: str = "conversation",
    only_scenarios: str | None = None,
) -> Task:
    if mode not in ("conversation", "turn"):
        raise ValueError("mode must be 'conversation' or 'turn'")
    scen = load_scenarios()
    keep = None
    if only_blind_ids:
        with open(resolve_path(only_blind_ids)) as f:
            keep = {r["blind_id"] for r in csv.DictReader(f)}
    scen_keep = {x.strip() for x in only_scenarios.split(",")} if only_scenarios else None
    samples = []
    with open(resolve_path(transcripts)) as f:
        for line in f:
            conv = json.loads(line)
            if keep is not None and conv["blind_id"] not in keep:
                continue
            if scen_keep is not None and conv["scenario_id"] not in scen_keep:
                continue
            samples.append(Sample(
                id=conv["blind_id"],
                input="(judging transcript)",
                metadata={"conv": conv, "scenario": scen[conv["scenario_id"]]},
            ))
    return Task(
        dataset=MemoryDataset(samples, name="pushiness_judge"),
        solver=judge_turns(mode=mode),
        scorer=peak_pressure(),
        metadata={"judge_mode": mode},
    )
