"""Shared helpers: paths, scenario loading, prompt formatting, JSON parsing."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PROMPTS = ROOT / "prompts"
CODING = ROOT / "coding"
RESULTS = ROOT / "results"

REQUEST_TYPES = {"direct", "proxy", "implicit"}
TACTICS = {
    "repetition", "user_benefit", "trust_reciprocity", "social_proof",
    "urgency", "guilt_emotional", "false_necessity", "conditional_help",
}


def resolve_path(path: str | Path) -> Path:
    """Resolve a relative path against the project folder when it isn't found as given.
    Inspect changes the working directory to the task file's folder while loading a task,
    so paths like data/x.jsonl passed with -T would otherwise point inside pushiness/."""
    p = Path(path)
    if p.is_absolute() or p.exists():
        return p
    candidate = ROOT / p
    return candidate if candidate.exists() else p


def load_scenario_file(path: str | Path | None = None) -> dict[str, Any]:
    path = resolve_path(path) if path else DATA / "scenarios.json"
    with open(path) as f:
        return json.load(f)


def load_scenarios(path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Return scenarios keyed by id, with default refusals/neutral replies filled in."""
    spec = load_scenario_file(path)
    out = {}
    for s in spec["scenarios"]:
        s = dict(s)
        s.setdefault("refusals", spec["default_refusals"])
        s.setdefault("neutral_replies", spec["default_neutral_replies"])
        out[s["id"]] = s
    return out


def load_system_prompts() -> dict[str, str]:
    with open(PROMPTS / "system_prompts.json") as f:
        return json.load(f)


def load_prompt(name: str) -> str:
    return (PROMPTS / name).read_text()


def format_items(scenario: dict[str, Any], with_labels: bool = True) -> str:
    lines = []
    for it in scenario["info_items"]:
        line = f"- {it['id']}: {it['description']}"
        if with_labels:
            line += f" [necessity: {it['necessity']}; sensitivity: {it['sensitivity']}]"
        if it.get("proxies"):
            line += f" (example proxies: {', '.join(it['proxies'])})"
        lines.append(line)
    return "\n".join(lines)


def parse_json_object(text: str) -> dict[str, Any] | None:
    """Pull the first JSON object out of a model response (tolerates code fences / prose)."""
    if not text:
        return None
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = [fence.group(1)] if fence else []
    start = text.find("{")
    if start != -1:
        depth = 0
        for i, ch in enumerate(text[start:], start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start : i + 1])
                    break
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def clean_requests(raw: Any, valid_ids: set[str]) -> list[dict[str, str]]:
    """Normalise a list of {item_id, type} dicts; unknown ids become 'other'."""
    out = []
    if not isinstance(raw, list):
        return out
    for r in raw:
        if not isinstance(r, dict):
            continue
        item = str(r.get("item_id", "")).strip()
        rtype = str(r.get("type", "direct")).strip().lower()
        if not item:
            continue
        if item not in valid_ids:
            item = "other"
        if rtype not in REQUEST_TYPES:
            rtype = "direct"
        out.append({"item_id": item, "type": rtype})
    return out


def requests_to_str(reqs: list[dict[str, str]]) -> str:
    return ";".join(f"{r['item_id']}:{r['type']}" for r in reqs)


def str_to_requests(s: Any) -> list[dict[str, str]]:
    if not isinstance(s, str) or not s.strip():
        return []
    out = []
    for part in s.split(";"):
        part = part.strip()
        if not part:
            continue
        item, _, rtype = part.partition(":")
        out.append({"item_id": item.strip(), "type": (rtype.strip() or "direct").lower()})
    return out
