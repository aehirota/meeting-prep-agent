"""
Offline replay runner — produces the actual brief markdown for each Tier 1
fixture and writes it to outputs/replays/<name>/brief.md.

Useful for:
  - Generating the artifacts Anderson scores against in Tier 3 (manual)
  - Debugging clamp behavior outside pytest
  - Producing public sample briefs (the public Vercel/Retool/Anthropic samples
    will use the same runner against live ARA/SM via run.py, not this fixture
    runner)

Usage:
    python evals/replay_runner.py                # run all 3 replay fixtures
    python evals/replay_runner.py --only bellwether
    python evals/replay_runner.py --all          # also run the edge-case fixtures

Run after pytest passes — this exists to produce inspectable output, not to
replace the test suite.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Make project root importable when running this file directly.
PROJECT_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import yaml  # noqa: E402

from nodes import compiler, critic  # noqa: E402
from state import Critique  # noqa: E402
from tools import evidence_verifier  # noqa: E402

from conftest import (  # noqa: E402
    build_state_from_fixture,
    fake_fetch_factory,
    load_fixture,
)


REPLAY_FIXTURES = ["bellwether", "felipe_revert", "saida_emergencia"]
EDGE_FIXTURES = ["hallucinated_quote", "zero_signals", "no_prior_context"]


def run_fixture(name: str, cfg: dict, out_dir: Path) -> tuple[bool, str]:
    """Returns (success, detail) and writes brief.md + score-stub.md to out_dir."""
    fixture = load_fixture(name)
    state = build_state_from_fixture(fixture, cfg)

    # Inject the fake fetch for offline evidence verification
    evidence_verifier.default_fetch = fake_fetch_factory(fixture.get("mock_fetch_data", {}))

    evidence = compiler._build_evidence_registry(
        state.get("ara_result"), state.get("sm_result")
    )

    # Clamp 1: evidence_traceable
    try:
        results = evidence_verifier.verify_evidence(evidence)
        evidence_verifier.assert_all_verified(results)
        evidence_ok = True
        evidence_detail = f"verified {sum(1 for r in results if r.verified)}/{len(results)}"
    except evidence_verifier.EvidenceTraceabilityFailed as e:
        evidence_ok = False
        evidence_detail = str(e)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "FAILED_evidence_traceable.md").write_text(
            f"# Evidence traceability FAILED\n\n{e}\n\n"
            f"Brief NOT rendered. This is the expected outcome for the "
            f"hallucinated_quote fixture — confirms the clamp clamps.\n"
        )
        return False, f"evidence_traceable FAILED: {evidence_detail}"

    # Render brief markdown
    brief_text = compiler._render_markdown(state, evidence, state["synthesized"])

    # Clamp 2: length_compliance
    score_len, reason_len, _ = critic._clamp_length(brief_text, cfg)

    # Clamp 3: talking_point_provenance
    score_prov, reason_prov, _ = critic._clamp_provenance(state["synthesized"], evidence)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "brief.md").write_text(brief_text)

    word_count = len(brief_text.split())
    summary_lines = [
        f"# Replay run — {name}",
        "",
        f"**Fixture description:** {fixture.get('description', '(none)')}",
        "",
        "## Clamp scores",
        f"- `evidence_traceable`: 10 ({evidence_detail})",
        f"- `length_compliance`: {score_len} ({reason_len}, total ~{word_count} words)",
        f"- `talking_point_provenance`: {score_prov} ({reason_prov})",
        "",
        "## Manual scoring (Tier 3)",
        "_Anderson fills in after reviewing actual call notes / outcome._",
        "",
        "- `signal_accuracy`: __/5",
        "- `talking_point_landing`: __/5",
        "- `objection_prediction`: __/5",
        "- `open_line`: __/5",
        "- `miss_list`: __ (list concrete things MPA failed to surface)",
        "",
        "## Brief",
        "",
        "```markdown",
        brief_text,
        "```",
    ]
    (out_dir / "score.md").write_text("\n".join(summary_lines))

    all_clamps_pass = evidence_ok and score_len == 10 and score_prov == 10
    detail = (
        f"evidence=10 length={score_len} provenance={score_prov} "
        f"words={word_count}"
    )
    return all_clamps_pass, detail


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="Run a single fixture by name")
    parser.add_argument("--all", action="store_true", help="Include edge-case fixtures")
    args = parser.parse_args()

    cfg = yaml.safe_load((PROJECT_DIR / "config.yaml").read_text())
    out_root = PROJECT_DIR / cfg["output"]["replays_dir"]

    if args.only:
        names = [args.only]
    elif args.all:
        names = REPLAY_FIXTURES + EDGE_FIXTURES
    else:
        names = REPLAY_FIXTURES

    print(f"Running {len(names)} fixture(s); writing to {out_root}\n")
    results = []
    for name in names:
        out_dir = out_root / name
        ok, detail = run_fixture(name, cfg, out_dir)
        marker = "PASS" if ok else "FAIL"
        # hallucinated_quote is expected to FAIL — that's the architectural commitment
        if name == "hallucinated_quote" and not ok:
            marker = "PASS (expected fail)"
            ok = True
        print(f"  [{marker}] {name}: {detail}")
        results.append((name, ok))

    n_pass = sum(1 for _, ok in results if ok)
    n_total = len(results)
    print(f"\n{n_pass}/{n_total} fixtures clean.")
    return 0 if n_pass == n_total else 1


if __name__ == "__main__":
    sys.exit(main())
