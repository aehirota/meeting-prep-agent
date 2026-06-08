"""
critic — 5-dimension scoring with 3 code-enforced clamps.

Day 1 status: STUB. Returns passed=True unconditionally so the pipeline
flows straight to compiler. No re-fire loop exercised yet.

Day 2 will:
  - evidence_traceable clamp: httpx fetch each §3/§4 source_url, grep for
    the verbatim quote, score 0 or 10
  - length_compliance clamp: word-count the compiled brief, score 0 or 10
    (compiler exposes word count via state.brief_markdown intermediate)
  - talking_point_provenance clamp: walk every §5 TalkingPoint.evidence_ids
    and verify each ID exists in the EvidenceItem registry built by compiler
  - recency_genuine: Sonnet-judged, asks if each §4 signal is within its
    type's recency window
  - actionability: Sonnet-judged, asks if §5/§6/§7 are concrete enough to use

The clamps are 0 or 10 — they cannot be partially satisfied. The Sonnet-judged
dimensions are 1-10. All five must be >= config.critic.min_per_dimension (7
for the Sonnet dims; the clamps' minimums are 10).
"""

from __future__ import annotations

import sys

from state import Critique, MeetingPrepState


def run(state: MeetingPrepState) -> dict:
    crit = state.get("critique") or Critique()
    crit.iteration += 1

    # Day 1 stub: pretend all dims passed. Day 2 implements the real clamps + judge.
    print(
        f"[critic] (stub) iter={crit.iteration} — Day 1 always passes; "
        "Day 2 wires the 3 code-enforced clamps + 2 Sonnet-judged dims.",
        file=sys.stderr,
    )
    crit.scores = {
        "evidence_traceable": 10,
        "length_compliance": 10,
        "talking_point_provenance": 10,
        "recency_genuine": 10,
        "actionability": 10,
    }
    crit.gaps = []
    crit.passed = True
    return {"critique": crit}
