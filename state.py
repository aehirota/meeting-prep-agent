"""
LangGraph state container.

Mirrors the architectural pattern from account-research-agent and signal-monitor:
TypedDict for the threaded state, Pydantic models for structured payloads,
reducers only where parallel writes happen.

Day 1 super-step (parallel): {invoke_ara, invoke_sm, loader-prior-context}.
After this PR, no other parallel writers exist — so the parallel-write
fields (ara_result, sm_result, prior_context_text) use Annotated channels
with a "last non-None wins" reducer to be explicit about intent.

Single-writer fields (synthesized_sections, critique, brief) use plain types.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Optional
from typing_extensions import TypedDict

from pydantic import BaseModel, Field


# ─── Input contract ───────────────────────────────────────


class MeetingInput(BaseModel):
    """Parsed from inputs/<name>.yaml; the user-facing contract for V1."""

    name: str = Field(description="Person you're meeting, e.g. 'Lindsey Grosser'")
    company: str = Field(description="Company domain, e.g. 'vercel.com'")
    meeting_datetime: datetime = Field(description="ISO 8601 timestamp with timezone")
    meeting_type: Literal[
        "discovery",
        "proposal_review",
        "advisory_followup",
        "consulting_close",
        "owner_to_owner",
        "re_engagement",
    ] = Field(description="Drives synthesizer tone + objection-map shape")
    role: Optional[str] = Field(
        default=None,
        description="Person's role at company; if absent, synthesizer infers from ARA",
    )
    prior_context_file: Optional[str] = Field(
        default=None,
        description="Path to a markdown file with prior conversation context. "
        "Optional in V1; if present, populates §2 (last-touch). "
        "V1.2 will auto-fetch via Gmail MCP.",
    )


# ─── Sibling composition results (subprocess JSON) ────────


class ARAResult(BaseModel):
    """Parsed account-research-agent JSON output. Pinned to schema_version 1.0."""

    schema_version: str
    domain: str
    summary: dict  # icp_fit / gtm_maturity / critique — keep loose for now
    brief_markdown: str


class SMResult(BaseModel):
    """Parsed signal-monitor JSON output. Pinned to schema_version 1.0."""

    schema_version: str
    run_id: str
    signals: list[dict]
    signals_count: int
    digest_text: str
    spend_total_usd: float


# ─── Synthesized brief sections (LLM-produced) ────────────


class TalkingPoint(BaseModel):
    """Single talking point with provenance — must reference at least one
    §3/§4 evidence ID. Enforced at compile time by the talking_point_provenance
    clamp (not just prompt-asked).
    """

    text: str = Field(description="The talking point itself, ≤ 30 words")
    evidence_ids: list[str] = Field(
        description="IDs of §3 (icp_*) or §4 (signal_*) evidence items this "
        "talking point traces back to. Must be non-empty.",
        min_length=1,
    )


class Objection(BaseModel):
    objection: str = Field(description="The likely objection, ≤ 20 words")
    response: str = Field(description="Suggested response, ≤ 40 words")


class SynthesizedSections(BaseModel):
    talking_points: list[TalkingPoint] = Field(min_length=3, max_length=3)
    objections: list[Objection] = Field(min_length=2, max_length=3)
    open_with: str = Field(description="Single sentence to open the call, ≤ 25 words")


# ─── Critic ───────────────────────────────────────────────


class CriticGap(BaseModel):
    """A specific deficiency the critic wants the orchestrator to fix.

    Mirrors account-research-agent's Gap pattern. target_node currently only
    ever resolves to 'synthesizer' in V1 (sibling results are inputs we can't
    re-fire cheaply), but the field is here for future expansion.
    """

    dimension: str
    target_node: Literal["synthesizer"] = "synthesizer"
    hint: str
    severity: float = Field(ge=0.0, le=1.0)


class Critique(BaseModel):
    iteration: int = 0
    # Per-dimension scores; all must clear config.critic.min_per_dimension.
    scores: dict[str, int] = Field(default_factory=dict)
    gaps: list[CriticGap] = Field(default_factory=list)
    passed: bool = False


# ─── Spend ledger (lifted from signal-monitor) ────────────


class SpendLedger(BaseModel):
    """Per-brief spend tracking. Cap enforced by SpendTracker in tools/."""

    total_usd: float = 0.0
    cap_usd: float = 0.50
    halted: bool = False
    halted_reason: Optional[str] = None
    # Per-node breakdown for debugging
    per_node_usd: dict[str, float] = Field(default_factory=dict)


# ─── Reducers ─────────────────────────────────────────────


def _last_non_none(a, b):
    """Reducer for parallel-write fields where exactly one node writes a
    non-None value. Explicit about intent: parallel writes are allowed but
    only one writer should produce a result per super-step.
    """
    if b is not None:
        return b
    return a


# ─── Main state ───────────────────────────────────────────


class MeetingPrepState(TypedDict, total=False):
    """The LangGraph state object threaded through every node."""

    # ─ Configuration / inputs (set by loader, read-only after) ─
    config: dict
    input: MeetingInput
    run_id: str

    # ─ Parallel-write fields from the composition super-step ──
    ara_result: Annotated[Optional[ARAResult], _last_non_none]
    sm_result: Annotated[Optional[SMResult], _last_non_none]
    prior_context_text: Annotated[Optional[str], _last_non_none]

    # ─ Single-writer fields ─
    synthesized: SynthesizedSections
    critique: Critique
    brief_markdown: str
    brief_json: dict

    # ─ Spend ─
    spend: SpendLedger


def init_state(input_payload: MeetingInput, config: dict, run_id: str) -> MeetingPrepState:
    return MeetingPrepState(
        config=config,
        input=input_payload,
        run_id=run_id,
        ara_result=None,
        sm_result=None,
        prior_context_text=None,
        critique=Critique(),
        spend=SpendLedger(cap_usd=config["budget"]["per_brief_cap_usd"]),
    )
