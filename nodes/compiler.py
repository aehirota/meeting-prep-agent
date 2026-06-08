"""
compiler — assembles the final brief markdown + JSON sidecar.

Walks ARA + SM results into a stable EvidenceItem registry (icp_1, icp_2,
signal_1, ...) that talking_point_provenance references. Writes:

  - outputs/briefs/{date}_{slug}.md  — human-readable brief
  - outputs/briefs/{date}_{slug}.json — structured sidecar with the same data

The sidecar is what downstream consumers (eval harness #12, future MCP server)
will read. The markdown is what humans read.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from schemas.brief import EvidenceItem
from state import (
    ARAResult,
    MeetingPrepState,
    Objection,
    SMResult,
    SynthesizedSections,
    TalkingPoint,
)


def _slugify(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9-]+", "-", s)
    return s.strip("-") or "unknown"


def _build_evidence_registry(
    ara: ARAResult | None, sm: SMResult | None
) -> list[EvidenceItem]:
    """Walk ARA + SM payloads into a flat, ID-stable evidence list.

    Convention: icp_1..N come from ARA (fit reasoning + override + pitch_hooks);
    signal_1..M come from SM (one per signal in signals[]).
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


def _render_markdown(
    state: MeetingPrepState,
    evidence: list[EvidenceItem],
    synth: SynthesizedSections,
) -> str:
    """Render the 7-section brief. Single source of truth for layout.

    Length-clamp lives on the OUTPUT of this function; Day 2's critic
    word-counts the returned string.
    """
    inp = state["input"]
    ara: ARAResult | None = state.get("ara_result")
    sm: SMResult | None = state.get("sm_result")
    prior = state.get("prior_context_text")

    lines: list[str] = []

    # §1 Header
    lines.append(f"# Pre-meeting brief — {inp.name} @ {inp.company}")
    lines.append("")
    when = inp.meeting_datetime.isoformat()
    lines.append(f"**When:** {when}  |  **Type:** {inp.meeting_type}")
    if inp.role:
        lines.append(f"**Role:** {inp.role}")
    lines.append("")

    # §2 Last-touch context (optional)
    if prior:
        lines.append("## Last-touch context")
        lines.append(prior.strip())
        lines.append("")

    # §3 ICP fit
    icp_items = [e for e in evidence if e.id.startswith("icp_")]
    if ara and icp_items:
        lines.append("## ICP fit")
        icp_fit = ara.summary.get("icp_fit", {}) or {}
        score = icp_fit.get("score", "?")
        stage = icp_fit.get("stage_guess", "?")
        sector = icp_fit.get("sector_guess", "?")
        lines.append(
            f"**Score:** {score}/5 (stage: {stage}, sector: {sector})"
        )
        if icp_fit.get("override_reasoning"):
            lines.append("")
            lines.append(f"**Disqualifier override:** {icp_fit['override_reasoning']}")
        if icp_fit.get("disqualifiers_hit"):
            lines.append("")
            lines.append(f"**Disqualifiers hit:** {', '.join(icp_fit['disqualifiers_hit'])}")
        for e in icp_items:
            lines.append(f"- `[{e.id}]` {e.summary}")
        lines.append("")

    # §4 Why now
    signal_items = [e for e in evidence if e.id.startswith("signal_")]
    lines.append("## Why now")
    if signal_items:
        for e in signal_items:
            lines.append(f"- `[{e.id}]` {e.summary}")
            if e.quote:
                lines.append(f"  > {e.quote}")
            if e.source_url:
                lines.append(f"  Source: {e.source_url}")
    else:
        lines.append(
            "_No buying-window signals detected for this company. "
            "Lead with discovery — no signal-led opener._"
        )
    lines.append("")

    # §5 Talking points
    lines.append("## Talking points")
    for i, tp in enumerate(synth.talking_points, start=1):
        provenance = ", ".join(tp.evidence_ids)
        lines.append(f"{i}. {tp.text} _(evidence: {provenance})_")
    lines.append("")

    # §6 Objections
    lines.append("## Likely objections")
    for obj in synth.objections:
        lines.append(f"- **{obj.objection}** → {obj.response}")
    lines.append("")

    # §7 Open with
    lines.append("## Open with")
    lines.append(f"> {synth.open_with}")
    lines.append("")

    # Audit footer
    spend = state.get("spend")
    if spend:
        lines.append("---")
        lines.append(
            f"_Run cost: ${spend.total_usd:.3f} / ${spend.cap_usd:.2f} cap_"
        )

    if sm:
        lines.append(
            f"_Signals from signal-monitor (schema_version={sm.schema_version}); "
            f"ICP from account-research-agent (schema_version={ara.schema_version if ara else '?'})._"
        )

    return "\n".join(lines)


def run(state: MeetingPrepState) -> dict:
    cfg = state["config"]
    inp = state["input"]
    ara: ARAResult | None = state.get("ara_result")
    sm: SMResult | None = state.get("sm_result")
    synth: SynthesizedSections | None = state.get("synthesized")

    if synth is None:
        raise RuntimeError(
            "compiler reached without synthesized sections — "
            "synthesizer must run before compiler."
        )

    evidence = _build_evidence_registry(ara, sm)
    brief_md = _render_markdown(state, evidence, synth)

    out_dir = Path(cfg["output"]["briefs_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    slug = _slugify(inp.company)
    md_path = out_dir / f"{date_str}_{slug}.md"
    json_path = out_dir / f"{date_str}_{slug}.json"

    md_path.write_text(brief_md)

    sidecar = {
        "schema_version": "1.0",
        "run_id": state.get("run_id"),
        "input": inp.model_dump(mode="json"),
        "evidence": [e.model_dump(mode="json") for e in evidence],
        "synthesized": synth.model_dump(mode="json"),
        "critique": (
            state["critique"].model_dump(mode="json") if state.get("critique") else None
        ),
        "ara_schema_version": ara.schema_version if ara else None,
        "sm_schema_version": sm.schema_version if sm else None,
        "spend_total_usd": state.get("spend").total_usd if state.get("spend") else 0.0,
    }
    json_path.write_text(json.dumps(sidecar, indent=2, default=str))

    print(f"[compiler] wrote {md_path}", file=sys.stderr)
    print(f"[compiler] wrote {json_path}", file=sys.stderr)
    return {"brief_markdown": brief_md, "brief_json": sidecar}
