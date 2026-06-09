"""
critic — 5-dimension scoring with 3 code-enforced clamps + 2 Sonnet-judged dims.

Day 2 REAL implementation. Replaces the Day 1 stub.

The three code-enforced clamps are pure Python. They run first; failures
short-circuit the LLM judge:

  1. evidence_traceable    — httpx fetch + substring match per signal quote
                             (raises EvidenceTraceabilityFailed; brief NOT shipped)
  2. length_compliance     — word-count the previewed brief markdown
                             (gap with hint; synthesizer retried)
  3. talking_point_provenance — every §5 talking point's evidence_ids must
                                exist in the registry built from ARA + SM
                                (gap with hint; synthesizer retried)

The two Sonnet-judged dimensions are short, deterministic-ish, and bounded
to a single completion (no agentic loop):

  4. recency_genuine — are §4 signals actually inside their type's window?
  5. actionability   — could the rep use §5/§6/§7 verbatim?

A critic gap targeting `synthesizer` is emitted when any dim < min_per_dimension
AND the gap is recoverable via re-synthesis. The orchestrator's max_retries
gate (currently 1) decides whether to retry or ship-with-failure.
"""

from __future__ import annotations

import re
import sys
from datetime import date, datetime, timezone

from nodes.compiler import _build_evidence_registry, _render_markdown
from schemas.brief import EvidenceItem
from state import Critique, CriticGap, MeetingPrepState, SynthesizedSections
from tools import anthropic_client, evidence_verifier
from tools.spend_tracker import SpendTracker


# ─── Recency windows per signal type (mirrors signal-monitor config) ────


_RECENCY_DAYS = {
    "funding_round": 120,
    "exec_move": 90,
    "relevant_jd": 45,
    "product_launch": 60,
    "tech_signal": 30,
    "news_strategic": 60,
}


# ─── Clamp 1: evidence_traceable ────────────────────────────


def _clamp_evidence_traceable(evidence: list[EvidenceItem]) -> tuple[int, str]:
    """Run the evidence verifier. Returns (score, reason).

    Score is 0 or 10 — code-enforced binary. If failed, raises
    EvidenceTraceabilityFailed (caller does not catch).
    """
    results = evidence_verifier.verify_evidence(evidence)
    failures = [r for r in results if not r.verified]
    if failures:
        # Raise — the brief is unshippable. The orchestrator does not retry
        # because no synthesis pass can recover from upstream-hallucinated
        # source content. Test goldens assert this exception is raised.
        evidence_verifier.assert_all_verified(results)
    verified_count = sum(1 for r in results if r.verified)
    return 10, f"verified {verified_count}/{len(results)} evidence items"


# ─── Clamp 2: length_compliance ─────────────────────────────


def _word_count(text: str) -> int:
    """Word count for length-compliance. Tokenize on whitespace; that matches
    how a reader scans a brief."""
    return len(re.findall(r"\S+", text))


def _clamp_length(brief_text: str, cfg: dict) -> tuple[int, str, str | None]:
    """Returns (score, reason, hint-or-None-if-passing).

    Hint is the instruction the synthesizer should follow on retry.
    """
    n = _word_count(brief_text)
    lo = cfg["brief"]["min_words"]
    hi = cfg["brief"]["max_words"]
    if lo <= n <= hi:
        return 10, f"length OK ({n} words within {lo}-{hi})", None
    if n < lo:
        deficit = lo - n
        return 0, (
            f"too short — {n} words (target {lo}-{hi}; needs +{deficit})"
        ), (
            f"The brief was {n} words; expand talking points and objections "
            f"to add ~{deficit} more words while staying under {hi}."
        )
    excess = n - hi
    return 0, (
        f"too long — {n} words (target {lo}-{hi}; trim {excess})"
    ), (
        f"The brief was {n} words; tighten talking points and objections "
        f"to cut ~{excess} words. Hit between {lo} and {hi}."
    )


# ─── Clamp 3: talking_point_provenance ──────────────────────


def _clamp_provenance(
    synth: SynthesizedSections, evidence: list[EvidenceItem]
) -> tuple[int, str, str | None]:
    """Every §5 talking point must reference at least one evidence ID that
    exists in the registry. Code-enforced — the synthesizer cannot talk its
    way past this.
    """
    valid_ids = {e.id for e in evidence}
    floating_tps: list[tuple[int, str]] = []  # (index, reason)

    for i, tp in enumerate(synth.talking_points, start=1):
        if not tp.evidence_ids:
            floating_tps.append((i, "no evidence_ids"))
            continue
        bad_ids = [eid for eid in tp.evidence_ids if eid not in valid_ids]
        if bad_ids:
            floating_tps.append(
                (i, f"references non-existent IDs: {', '.join(bad_ids)}")
            )

    if not floating_tps:
        return 10, f"all {len(synth.talking_points)} talking points cite valid evidence IDs", None

    detail = "; ".join(f"TP#{i}: {reason}" for i, reason in floating_tps)
    return 0, f"floating talking points — {detail}", (
        f"Every talking point MUST cite at least one evidence_id from the "
        f"registry. Fix: {detail}. Valid IDs: {sorted(valid_ids)}."
    )


# ─── Sonnet-judged dimensions ───────────────────────────────


def _parse_judge_output(text: str) -> dict:
    """Parse the critic prompt's expected plain-text format.

    Format (per prompts/critic.md):
        recency_genuine: <int>
        recency_genuine_reason: <text>
        actionability: <int>
        actionability_reason: <text>
        overall_gap_hint: <text>
    """
    fields = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([a-z_]+)\s*:\s*(.*)$", line)
        if m:
            fields[m.group(1)] = m.group(2).strip()

    def _int(k: str, default: int = 5) -> int:
        try:
            return int(fields.get(k, default))
        except (TypeError, ValueError):
            return default

    return {
        "recency_genuine": max(1, min(10, _int("recency_genuine"))),
        "recency_genuine_reason": fields.get("recency_genuine_reason", ""),
        "actionability": max(1, min(10, _int("actionability"))),
        "actionability_reason": fields.get("actionability_reason", ""),
        "overall_gap_hint": fields.get("overall_gap_hint", ""),
    }


def _signals_with_age(state: MeetingPrepState) -> list[str]:
    """Render each §4 signal as one line with days-since for the judge."""
    sm = state.get("sm_result")
    if not sm or not sm.signals:
        return []
    today = date.today()
    lines = []
    for sig in sm.signals:
        d = sig.get("signal_date")
        if isinstance(d, str):
            try:
                d_parsed = date.fromisoformat(d)
                age = (today - d_parsed).days
            except ValueError:
                age = -1
        else:
            age = -1
        window = _RECENCY_DAYS.get(sig.get("type"), 60)
        lines.append(
            f"- type={sig.get('type')} signal_date={d} age={age}d window={window}d "
            f"(URL: {sig.get('source_url')})"
        )
    return lines


def _judge_two_dims(
    brief_text: str, signal_lines: list[str], tracker: SpendTracker, cfg: dict
) -> dict:
    """Single Sonnet completion judging both recency_genuine + actionability."""
    today_iso = datetime.now(timezone.utc).date().isoformat()
    system = anthropic_client.load_prompt("critic")
    user_parts = [
        f"Today: {today_iso}",
        "",
        "Signals from §4 with age vs. window:",
        *(signal_lines or ["(no signals — §4 reads 'lead with discovery')"]),
        "",
        "Full brief (you are judging recency_genuine and actionability):",
        "```markdown",
        brief_text,
        "```",
    ]
    out = anthropic_client.call_text(
        model=cfg["models"]["critic"],
        system=system,
        user="\n".join(user_parts),
        max_tokens=512,
        tracker=tracker,
        label="critic",
    )
    return _parse_judge_output(out)


# ─── Main critic node ──────────────────────────────────────


def run(state: MeetingPrepState) -> dict:
    cfg = state["config"]
    synth = state.get("synthesized")
    if synth is None:
        raise RuntimeError("critic reached without synthesized sections")

    crit = state.get("critique") or Critique()
    crit.iteration += 1

    # Hydrate the spend tracker from the ledger so the judge call charges
    # against the running per-brief cap.
    ledger = state.get("spend")
    tracker = SpendTracker(
        cap_usd=ledger.cap_usd if ledger else cfg["budget"]["per_brief_cap_usd"],
        total_usd=ledger.total_usd if ledger else 0.0,
        per_node_usd=dict(ledger.per_node_usd) if ledger else {},
    )

    evidence = _build_evidence_registry(state.get("ara_result"), state.get("sm_result"))

    # Render a preview of the brief for length + judge inputs.
    # The compiler will re-render and write the final files on the next step.
    brief_preview = _render_markdown(state, evidence, synth)

    # ─── Clamp 1: evidence_traceable (raises if failed) ─────
    print(f"[critic] iter={crit.iteration} clamp 1/3: evidence_traceable", file=sys.stderr)
    score_evidence, reason_evidence = _clamp_evidence_traceable(evidence)

    # ─── Clamp 2: length_compliance ─────────────────────────
    print(f"[critic] iter={crit.iteration} clamp 2/3: length_compliance", file=sys.stderr)
    score_length, reason_length, hint_length = _clamp_length(brief_preview, cfg)

    # ─── Clamp 3: talking_point_provenance ──────────────────
    print(f"[critic] iter={crit.iteration} clamp 3/3: talking_point_provenance", file=sys.stderr)
    score_provenance, reason_provenance, hint_provenance = _clamp_provenance(synth, evidence)

    # ─── Sonnet judge ───────────────────────────────────────
    print(f"[critic] iter={crit.iteration} sonnet judge: recency + actionability", file=sys.stderr)
    judge = _judge_two_dims(brief_preview, _signals_with_age(state), tracker, cfg)

    crit.scores = {
        "evidence_traceable": score_evidence,
        "length_compliance": score_length,
        "talking_point_provenance": score_provenance,
        "recency_genuine": judge["recency_genuine"],
        "actionability": judge["actionability"],
    }

    # ─── Aggregate ──────────────────────────────────────────
    min_per_dim = cfg["critic"]["min_per_dimension"]
    min_evidence = cfg["critic"]["min_evidence_traceable"]
    min_length = cfg["critic"]["min_length_compliance"]
    min_provenance = cfg["critic"]["min_talking_point_provenance"]

    crit.passed = (
        score_evidence >= min_evidence
        and score_length >= min_length
        and score_provenance >= min_provenance
        and judge["recency_genuine"] >= min_per_dim
        and judge["actionability"] >= min_per_dim
    )

    crit.gaps = []
    # Code-clamp gaps with concrete hints take priority over Sonnet hints.
    if score_length < min_length and hint_length:
        crit.gaps.append(CriticGap(
            dimension="length_compliance",
            target_node="synthesizer",
            hint=hint_length,
            severity=0.9,
        ))
    if score_provenance < min_provenance and hint_provenance:
        crit.gaps.append(CriticGap(
            dimension="talking_point_provenance",
            target_node="synthesizer",
            hint=hint_provenance,
            severity=1.0,
        ))
    if (judge["recency_genuine"] < min_per_dim or judge["actionability"] < min_per_dim) and judge["overall_gap_hint"] and judge["overall_gap_hint"] != "(no gap)":
        crit.gaps.append(CriticGap(
            dimension="judge_dims",
            target_node="synthesizer",
            hint=judge["overall_gap_hint"],
            severity=0.7,
        ))

    print(
        f"[critic] iter={crit.iteration} done — passed={crit.passed} "
        f"scores={crit.scores} gaps={len(crit.gaps)} "
        f"spend now ${tracker.total_usd:.4f}",
        file=sys.stderr,
    )

    return {"critique": crit, "spend": tracker.to_ledger()}
