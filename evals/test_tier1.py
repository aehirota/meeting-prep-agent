"""
Tier 1 offline goldens. Zero API spend; runs on every commit.

Six fixtures cover the V1 ship-gate matrix:

  - 3 replays (calls Anderson was in the room for):
      bellwether, felipe_revert, saida_emergencia
  - 3 edge-case clamp tests:
      hallucinated_quote   — evidence_traceable clamp MUST raise
      zero_signals         — brief still renders, §4 says "lead with discovery"
      no_prior_context     — §2 omitted; brief still renders

Note: the Sonnet judge dimensions (recency_genuine, actionability) are NOT
covered here — those are Sonnet calls and live in Tier 2 (live smoke) and
Tier 3 (replay scoring). Tier 1 exercises the three CODE-ENFORCED clamps +
compiler render + the EvidenceTraceabilityFailed safety mechanism.
"""

from __future__ import annotations

import pytest

from nodes import compiler, critic
from tools import evidence_verifier

from .conftest import (
    build_state_from_fixture,
    fake_fetch_factory,
    load_fixture,
)


PASS_FIXTURES = ["bellwether", "felipe_revert", "saida_emergencia", "zero_signals", "no_prior_context"]
FAIL_FIXTURES = ["hallucinated_quote"]


# ─── Clamp 1: evidence_traceable ────────────────────────────


@pytest.mark.parametrize("name", PASS_FIXTURES)
def test_evidence_traceable_passes(name, cfg, monkeypatch):
    fixture = load_fixture(name)
    monkeypatch.setattr(
        evidence_verifier,
        "default_fetch",
        fake_fetch_factory(fixture.get("mock_fetch_data", {})),
    )

    state = build_state_from_fixture(fixture, cfg)
    evidence = compiler._build_evidence_registry(
        state.get("ara_result"), state.get("sm_result")
    )
    results = evidence_verifier.verify_evidence(evidence)
    failed = [r for r in results if not r.verified]
    assert not failed, f"{name}: unexpected verification failures: {failed}"


def test_evidence_traceable_raises_on_hallucination(cfg, monkeypatch):
    """SM-pattern smoke: a fabricated quote attributed to a real URL must
    fail the clamp. If this test ever passes (the exception isn't raised),
    the architectural commitment is broken."""
    fixture = load_fixture("hallucinated_quote")
    monkeypatch.setattr(
        evidence_verifier,
        "default_fetch",
        fake_fetch_factory(fixture["mock_fetch_data"]),
    )

    state = build_state_from_fixture(fixture, cfg)
    evidence = compiler._build_evidence_registry(
        state.get("ara_result"), state.get("sm_result")
    )
    results = evidence_verifier.verify_evidence(evidence)
    with pytest.raises(evidence_verifier.EvidenceTraceabilityFailed):
        evidence_verifier.assert_all_verified(results)


# ─── Clamp 2: length_compliance ────────────────────────────


@pytest.mark.parametrize("name", PASS_FIXTURES)
def test_length_compliance_passes(name, cfg):
    """Render the brief from fixture data and assert word count lands in
    config band. Catches synthesizer drift and template-induced length issues."""
    fixture = load_fixture(name)
    state = build_state_from_fixture(fixture, cfg)
    evidence = compiler._build_evidence_registry(
        state.get("ara_result"), state.get("sm_result")
    )
    brief_text = compiler._render_markdown(state, evidence, state["synthesized"])
    score, reason, hint = critic._clamp_length(brief_text, cfg)
    assert score == 10, f"{name}: {reason}; hint: {hint}; brief={brief_text}"


# ─── Clamp 3: talking_point_provenance ─────────────────────


@pytest.mark.parametrize("name", PASS_FIXTURES)
def test_provenance_passes(name, cfg):
    fixture = load_fixture(name)
    state = build_state_from_fixture(fixture, cfg)
    evidence = compiler._build_evidence_registry(
        state.get("ara_result"), state.get("sm_result")
    )
    score, reason, hint = critic._clamp_provenance(state["synthesized"], evidence)
    assert score == 10, f"{name}: {reason}; hint: {hint}"


# ─── Compiler render smoke ──────────────────────────────────


@pytest.mark.parametrize("name", PASS_FIXTURES)
def test_compiler_renders(name, cfg, tmp_path):
    """Compiler writes both markdown + JSON sidecar without exception, and the
    JSON sidecar contains the required top-level keys."""
    fixture = load_fixture(name)
    # config dicts are mutable in pytest scope; override the output path so we
    # don't pollute real outputs/briefs/
    cfg_copy = dict(cfg)
    cfg_copy["output"] = dict(cfg["output"], briefs_dir=str(tmp_path / "briefs"))

    state = build_state_from_fixture(fixture, cfg_copy)
    # critic must populate state["critique"] before compiler runs in prod;
    # for this smoke we inject a trivial pass-state.
    from state import Critique

    state["critique"] = Critique(
        iteration=1,
        scores={"evidence_traceable": 10, "length_compliance": 10},
        passed=True,
    )

    out = compiler.run(state)
    assert "brief_markdown" in out
    assert "brief_json" in out
    sidecar = out["brief_json"]
    assert sidecar["schema_version"] == "1.0"
    assert sidecar["input"]["company"] == fixture["input"]["company"]
    assert isinstance(sidecar["evidence"], list)


# ─── Provenance failure mode ────────────────────────────────


def test_provenance_fails_when_id_missing(cfg):
    """Build a state where a talking point references a non-existent evidence
    ID. Clamp must score 0 + emit a fix hint."""
    fixture = load_fixture("bellwether")
    state = build_state_from_fixture(fixture, cfg)
    # Mutate the first talking point to reference a fake ID
    synth = state["synthesized"]
    synth.talking_points[0].evidence_ids = ["icp_99999"]
    evidence = compiler._build_evidence_registry(
        state.get("ara_result"), state.get("sm_result")
    )
    score, reason, hint = critic._clamp_provenance(synth, evidence)
    assert score == 0
    assert "icp_99999" in reason
    assert hint is not None
