"""
Shared pytest scaffolding for Tier 1 offline goldens.

The tests do not hit Anthropic, do not invoke ARA/SM subprocesses, and do
not fetch URLs. All inputs come from JSON fixtures under evals/fixtures/.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from state import (
    ARAResult,
    MeetingInput,
    Objection,
    SMResult,
    SynthesizedSections,
    TalkingPoint,
    init_state,
)


PROJECT_DIR = Path(__file__).parent.parent
FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def cfg() -> dict:
    """Parsed config.yaml — same one production uses. No test-specific overrides."""
    return yaml.safe_load((PROJECT_DIR / "config.yaml").read_text())


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text())


def build_state_from_fixture(fixture: dict, cfg: dict) -> Any:
    """Wire a MeetingPrepState populated from the fixture's pre-recorded payloads.

    The fixture is a dict with the same shape downstream nodes would have
    produced from real subprocess calls + a real LLM synthesizer pass.
    """
    inp = MeetingInput(**fixture["input"])
    state = init_state(inp, cfg, run_id=f"test-{fixture['name']}")

    if fixture.get("ara_result") is not None:
        state["ara_result"] = ARAResult(**fixture["ara_result"])
    if fixture.get("sm_result") is not None:
        state["sm_result"] = SMResult(**fixture["sm_result"])
    if fixture.get("prior_context_text") is not None:
        state["prior_context_text"] = fixture["prior_context_text"]

    if fixture.get("synthesized") is not None:
        s = fixture["synthesized"]
        state["synthesized"] = SynthesizedSections(
            talking_points=[TalkingPoint(**tp) for tp in s["talking_points"]],
            objections=[Objection(**o) for o in s["objections"]],
            open_with=s["open_with"],
        )
    return state


def fake_fetch_factory(mock_data: dict[str, str]):
    """Returns a fetch function that looks up URLs in a dict instead of httpx.

    Used to monkey-patch evidence_verifier.default_fetch during offline tests.
    """

    def _fn(url: str) -> str:
        return mock_data.get(url, "")

    return _fn
