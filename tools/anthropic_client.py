"""
Thin wrapper around the Anthropic SDK direct. No LangChain wrappers.

Mirrors the pattern from account-research-agent and signal-monitor:
- load_prompt() reads system prompts from prompts/ as .md files
- call_structured() forces a tool-use call binding to a Pydantic schema
- call_text() for plain text completions
- _heal_input() coerces Haiku's occasional JSON-stringified list quirk
- SpendTracker integration: every call charges optimistically before the API hit
- Bounded concurrency semaphore for Tier 1 rate-limit safety
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Optional, Type, TypeVar

from anthropic import Anthropic
from pydantic import BaseModel

from tools.spend_tracker import SpendTracker

_client: Optional[Anthropic] = None
PROMPTS_DIR = Path(__file__).parent.parent / "prompts"

T = TypeVar("T", bound=BaseModel)


# ─── Concurrency clamp (rate-limit-aware orchestration) ─────
#
# MPA only calls Anthropic 2-3 times per brief (synthesizer + critic + maybe
# one retry), so this rarely fires. Kept as architectural consistency with
# signal-monitor (same pattern across the trilogy).
#
# Configurable via env var ANTHROPIC_MAX_CONCURRENT (default 2).


def _max_concurrent() -> int:
    try:
        return max(1, int(os.environ.get("ANTHROPIC_MAX_CONCURRENT", "2")))
    except (TypeError, ValueError):
        return 2


_CONCURRENCY_GATE = threading.BoundedSemaphore(_max_concurrent())


def client() -> Anthropic:
    global _client
    if _client is None:
        _client = Anthropic(
            api_key=os.environ["ANTHROPIC_API_KEY"],
            max_retries=5,
        )
    return _client


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text()


# Anthropic pricing as of 2026 — per million tokens.
_PRICING = {
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00},
    "claude-haiku-4-5-20251001": {"input": 0.80, "output": 4.00},
}


def _cost_estimate_for(model: str, max_tokens: int) -> float:
    """Pessimistic pre-call estimate. Charged BEFORE the API call; handle
    is adjusted to actual after the call returns with usage metadata."""
    price = _PRICING.get(model, {"input": 3.00, "output": 15.00})
    est_input_tokens = 4_000  # MPA's synth prompt is larger than SM's (composes ARA + SM context)
    return (
        est_input_tokens * price["input"] / 1_000_000
        + max_tokens * price["output"] / 1_000_000
    )


def _actual_cost(model: str, usage) -> float:
    price = _PRICING.get(model, {"input": 3.00, "output": 15.00})
    return (
        usage.input_tokens * price["input"] / 1_000_000
        + usage.output_tokens * price["output"] / 1_000_000
    )


def _heal_input(v):
    """Recursively coerce JSON-stringified lists/dicts back to actual types.

    Same lesson as account-research-agent + signal-monitor: Haiku occasionally
    emits list-typed structured-output fields as JSON-encoded strings instead
    of native arrays. Coerce defensively before Pydantic validation.
    """
    if isinstance(v, dict):
        return {k: _heal_input(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_heal_input(x) for x in v]
    if isinstance(v, str):
        s = v.strip()
        if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
            try:
                return json.loads(s)
            except Exception:
                pass
    return v


def call_structured(
    *,
    model: str,
    system: str,
    user: str,
    schema: Type[T],
    max_tokens: int = 4096,
    cache_system: bool = True,
    tracker: SpendTracker,
    label: str,
) -> T:
    """Force a tool call whose input matches `schema`. Returns validated model.

    Charges the tracker. Raises BudgetExceeded if the cap would be hit.
    """
    tool_name = "emit_" + schema.__name__.lower()
    system_block = (
        [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if cache_system
        else system
    )

    est = _cost_estimate_for(model, max_tokens)
    with tracker.charge(label, est_usd=est) as handle:
        with _CONCURRENCY_GATE:
            resp = client().messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system_block,
                tools=[
                    {
                        "name": tool_name,
                        "description": f"Emit a {schema.__name__} object.",
                        "input_schema": schema.model_json_schema(),
                    }
                ],
                tool_choice={"type": "tool", "name": tool_name},
                messages=[{"role": "user", "content": user}],
            )
        handle.adjust(_actual_cost(model, resp.usage))

    for block in resp.content:
        if block.type == "tool_use" and block.name == tool_name:
            return schema.model_validate(_heal_input(block.input))
    raise RuntimeError(
        f"Model did not emit the {tool_name} tool. Response: {resp.content}"
    )


def call_text(
    *,
    model: str,
    system: str,
    user: str,
    max_tokens: int = 1024,
    cache_system: bool = True,
    tracker: SpendTracker,
    label: str,
) -> str:
    """Plain text completion for short generative tasks (e.g. critic
    judging two dimensions in a single completion)."""
    system_block = (
        [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if cache_system
        else system
    )
    est = _cost_estimate_for(model, max_tokens)
    with tracker.charge(label, est_usd=est) as handle:
        with _CONCURRENCY_GATE:
            resp = client().messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system_block,
                messages=[{"role": "user", "content": user}],
            )
        handle.adjust(_actual_cost(model, resp.usage))
    return resp.content[0].text
