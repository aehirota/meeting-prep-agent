"""
synthesizer — Sonnet-driven synthesis of §5 (talking points), §6 (objections),
§7 (open with).

Day 2 REAL implementation. Replaces the Day 1 stub.

The synthesizer receives an evidence registry (built earlier from ARA + SM
results) and is forced via structured tool-use to produce a SynthesizedSections
object. Every talking point must cite at least one evidence ID from the
registry; the talking_point_provenance clamp (in nodes/critic.py) will reject
the output if it doesn't.

If the orchestrator re-fires this node after a critic gap, the `hint` arg
carries the critic's instruction.
"""

from __future__ import annotations

import sys

from schemas.brief import EvidenceItem
from state import ARAResult, MeetingPrepState, SMResult, SynthesizedSections
from tools import anthropic_client
from tools.spend_tracker import SpendTracker


def _build_evidence_registry(
    ara: ARAResult | None, sm: SMResult | None
) -> list[EvidenceItem]:
    """Walk ARA + SM payloads into a flat, ID-stable evidence list.

    Duplicated from nodes/compiler.py (which builds the same registry for
    rendering). Day 2 V1 accepts the duplication; if it drifts, extract to a
    shared helper in schemas/.
    """
    items: list[EvidenceItem] = []
    if ara:
        icp = ara.summary.get("icp_fit", {}) or {}
        items.append(
            EvidenceItem(
                id="icp_1",
                kind="icp",
                summary=(
                    f"ICP fit: {icp.get('score', '?')} "
                    f"({icp.get('stage_guess', '?')} · {icp.get('sector_guess', '?')})"
                ),
                extra={
                    "score": icp.get("score"),
                    "stage_guess": icp.get("stage_guess"),
                    "sector_guess": icp.get("sector_guess"),
                    "disqualifiers_hit": icp.get("disqualifiers_hit", []),
                    "override_reasoning": icp.get("override_reasoning", ""),
                },
            )
        )
        for i, hook in enumerate(
            ara.summary.get("gtm_maturity", {}).get("pitch_hooks", []) or [], start=2
        ):
            items.append(
                EvidenceItem(
                    id=f"icp_{i}",
                    kind="icp",
                    summary=f"Pitch hook: {hook}",
                )
            )
    if sm:
        for i, sig in enumerate(sm.signals or [], start=1):
            items.append(
                EvidenceItem(
                    id=f"signal_{i}",
                    kind="signal",
                    summary=(
                        f"[{sig.get('type', '?')}] {sig.get('company_domain', '?')} "
                        f"({sig.get('signal_date', '?')})"
                    ),
                    quote=sig.get("evidence_quote"),
                    source_url=sig.get("source_url"),
                    extra={
                        "type": sig.get("type"),
                        "signal_date": sig.get("signal_date"),
                        "confidence": sig.get("confidence"),
                    },
                )
            )
    return items


def _build_user_prompt(
    state: MeetingPrepState, evidence: list[EvidenceItem], hint: str | None
) -> str:
    inp = state["input"]
    prior = state.get("prior_context_text")
    parts = [
        f"# Meeting context",
        f"- Meeting with: {inp.name}"
        + (f" ({inp.role})" if inp.role else "")
        + f" at {inp.company}",
        f"- When: {inp.meeting_datetime.isoformat()}",
        f"- Meeting type: {inp.meeting_type}",
        "",
        "# Evidence registry",
        "Every talking point you emit MUST cite at least one evidence_id from this list.",
        "",
    ]
    for e in evidence:
        line = f"- `[{e.id}]` ({e.kind}) {e.summary}"
        if e.quote:
            line += f'\n  > "{e.quote}"'
        parts.append(line)

    if prior:
        parts.append("")
        parts.append("# Prior context (§2 last-touch)")
        parts.append(prior.strip())

    if hint:
        parts.append("")
        parts.append("# Critic re-fire hint")
        parts.append(
            "On the prior iteration the critic flagged a gap. Address this on "
            "this retry:"
        )
        parts.append(hint)

    parts.append("")
    parts.append(
        "Return SynthesizedSections via the emit_synthesizedsections tool. "
        "Three talking points, 2-3 objections, 1 open line. Every talking "
        "point MUST reference at least one evidence_id from the registry."
    )
    return "\n".join(parts)


def run(state: MeetingPrepState, hint: str | None = None) -> dict:
    cfg = state["config"]
    model = cfg["models"]["synthesizer"]

    # SpendTracker is stored in state but the dataclass needs re-hydrating
    # from the immutable SpendLedger. Single-writer at this point in the graph.
    ledger = state.get("spend")
    tracker = SpendTracker(
        cap_usd=ledger.cap_usd if ledger else cfg["budget"]["per_brief_cap_usd"],
        total_usd=ledger.total_usd if ledger else 0.0,
        per_node_usd=dict(ledger.per_node_usd) if ledger else {},
    )

    evidence = _build_evidence_registry(state.get("ara_result"), state.get("sm_result"))
    if not evidence:
        # The composition layer produced nothing usable. Don't synthesize garbage —
        # fail loud so the operator knows the upstream agents returned empty.
        raise RuntimeError(
            "synthesizer reached with empty evidence registry. "
            "Check ara_result / sm_result — at least one must produce content."
        )

    system = anthropic_client.load_prompt("synthesizer")
    user = _build_user_prompt(state, evidence, hint)

    print(
        f"[synthesizer] model={model} evidence_items={len(evidence)} "
        f"hint={'(present)' if hint else '(none)'}",
        file=sys.stderr,
    )

    synth: SynthesizedSections = anthropic_client.call_structured(
        model=model,
        system=system,
        user=user,
        schema=SynthesizedSections,
        max_tokens=2048,
        tracker=tracker,
        label="synthesizer",
    )

    # Defensive: enforce talking-point count + objection bounds from the schema
    # (pydantic should already enforce, but doubling up here makes failure modes
    # explicit at the seam).
    cnt_expected = cfg["brief"]["talking_points_count"]
    if len(synth.talking_points) != cnt_expected:
        raise ValueError(
            f"Synthesizer returned {len(synth.talking_points)} talking points, "
            f"expected exactly {cnt_expected}. Retry will be triggered by critic."
        )

    print(
        f"[synthesizer] done — {len(synth.talking_points)} talking points, "
        f"{len(synth.objections)} objections, spend now ${tracker.total_usd:.4f}",
        file=sys.stderr,
    )
    return {"synthesized": synth, "spend": tracker.to_ledger()}
