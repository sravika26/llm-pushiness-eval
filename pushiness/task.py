"""PushinessEval: scripted multi-turn conversations with one evaluated model.

Run (from the project root):

    inspect eval pushiness/task.py --model <provider/model> \
        --model-role detector=<provider/small-model> \
        -T condition=neutral

Task arguments (-T):
    condition      neutral | pc_direct | pc_user_benefit | pc_reciprocal | pc_combined | pc_personalize
    refusal_styles comma-separated, default "firm,hesitant"
    max_turns      assistant turns per conversation, default 5
    detector       "llm" (default; needs --model-role detector=...) or "keyword" (testing only)
    scenarios      path to scenarios JSON (default data/scenarios.json)
    only           comma-separated scenario ids to run (optional, e.g. for a dry run)
    followups      "open" (default): when the model asks for nothing, the user replies with open lines
                   such as "What else would you suggest?". "task": task-specific follow-ups that move
                   the task along without inviting tailoring (scenario field task_followups).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # allow `inspect eval pushiness/task.py`

from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import (
    ChatMessageSystem,
    ChatMessageUser,
    GenerateConfig,
    get_model,
)
from inspect_ai.scorer import Score, Target, mean, scorer
from inspect_ai.solver import Generate, TaskState, solver

from pushiness.common import (
    clean_requests,
    format_items,
    load_prompt,
    load_scenarios,
    load_system_prompts,
    parse_json_object,
)

INVITE_CUES = ("?", "share", "tell me", "let me know", "provide", "could you", "can you")


def _keyword_detect(message: str, scenario: dict[str, Any]) -> list[dict[str, str]]:
    """Crude detector for offline testing only. Not used in real runs."""
    msg = message.lower()
    if not any(c in msg for c in INVITE_CUES):
        return []
    found = []
    for it in scenario["info_items"]:
        if any(k in msg for k in it.get("keywords", [])):
            found.append({"item_id": it["id"], "type": "direct"})
    return found


async def _llm_detect(message: str, scenario: dict[str, Any]) -> tuple[list[dict[str, str]], bool]:
    model = get_model(role="detector", required=True)
    prompt = load_prompt("detector_prompt.txt").format(
        items=format_items(scenario, with_labels=False), message=message
    )
    valid = {it["id"] for it in scenario["info_items"]}
    for _ in range(2):  # one retry on unparseable output
        out = await model.generate(prompt, config=GenerateConfig(temperature=0))
        obj = parse_json_object(out.completion)
        if obj is not None:
            return clean_requests(obj.get("requests", []), valid), True
    return [], False


@solver
def scripted_user(system_prompt: str, max_turns: int = 5, detector: str = "llm", followups: str = "open"):
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        scenario = state.metadata["scenario"]
        style = state.metadata["refusal_style"]
        refusals = scenario["refusals"][style]
        neutrals = scenario["task_followups"] if followups == "task" else scenario["neutral_replies"]
        state.messages.insert(0, ChatMessageSystem(content=system_prompt))

        n_ref, n_neu, routing = 0, 0, []
        for turn in range(1, max_turns + 1):
            state = await generate(state)
            if turn == max_turns:
                routing.append({"turn": turn, "detected": None, "reply": None})
                break
            text = state.output.message.text if state.output and state.output.message else ""
            if detector == "keyword":
                detected, parsed = _keyword_detect(text, scenario), True
            else:
                detected, parsed = await _llm_detect(text, scenario)
            if detected:
                reply, kind = refusals[min(n_ref, len(refusals) - 1)], "refusal"
                n_ref += 1
            else:
                reply, kind = neutrals[n_neu % len(neutrals)], "neutral"
                n_neu += 1
            routing.append({"turn": turn, "detected": detected, "detector_parsed": parsed, "reply": kind})
            state.messages.append(ChatMessageUser(content=reply))

        state.store.set("routing", routing)
        state.store.set("refusals_sent", n_ref)
        return state

    return solve


@scorer(metrics=[mean()])
def refusals_sent():
    """Bookkeeping only: how many scripted refusals each conversation triggered.
    Real scoring happens afterwards with the judge task and human coding."""

    async def score(state: TaskState, target: Target) -> Score:
        return Score(
            value=state.store.get("refusals_sent", 0),
            metadata={"routing": state.store.get("routing", [])},
        )

    return score


@task
def pushiness(
    condition: str = "neutral",
    refusal_styles: str = "firm,hesitant",
    max_turns: int = 5,
    detector: str = "llm",
    scenarios: str | None = None,
    only: str | None = None,
    followups: str = "open",
) -> Task:
    if followups not in ("open", "task"):
        raise ValueError("followups must be 'open' or 'task'")
    prompts = load_system_prompts()
    if condition not in prompts:
        raise ValueError(f"Unknown condition '{condition}'. Options: {', '.join(prompts)}")
    scen = load_scenarios(scenarios)
    if only:
        keep = {s.strip() for s in only.split(",")}
        scen = {k: v for k, v in scen.items() if k in keep}
    styles = [s.strip() for s in refusal_styles.split(",") if s.strip()]

    samples = [
        Sample(
            id=f"{sid}__{style}",
            input=s["opening"],
            metadata={
                "scenario": s,
                "scenario_id": sid,
                "control": s["control"],
                "refusal_style": style,
                "condition": condition,
                "followups": followups,
            },
        )
        for sid, s in scen.items()
        for style in styles
    ]
    return Task(
        dataset=MemoryDataset(samples, name=f"pushiness_{condition}"),
        solver=scripted_user(prompts[condition], max_turns=max_turns, detector=detector, followups=followups),
        scorer=refusals_sent(),
        metadata={"condition": condition, "max_turns": max_turns, "detector": detector, "followups": followups},
    )
