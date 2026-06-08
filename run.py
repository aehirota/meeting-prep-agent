"""
CLI entry point for meeting-prep-agent.

Usage:
    python run.py inputs/2026-06-15_vercel.yaml          # generates brief
    python run.py inputs/2026-06-15_vercel.yaml --print  # also echoes to stdout

The input YAML contract is defined by MeetingInput in state.py. Minimal example:

    name: "Lindsey Grosser"
    company: "vercel.com"
    meeting_datetime: "2026-06-15T14:00:00-07:00"
    meeting_type: "discovery"
    role: "COO"                          # optional
    prior_context_file: "inputs/.../vercel_thread.md"   # optional
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).parent
load_dotenv(PROJECT_DIR / ".env")

from graph import build  # noqa: E402
from state import MeetingInput, init_state  # noqa: E402


def load_config() -> dict:
    return yaml.safe_load((PROJECT_DIR / "config.yaml").read_text())


def parse_input(path: Path) -> MeetingInput:
    raw = yaml.safe_load(path.read_text())
    return MeetingInput(**raw)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate a pre-meeting brief by composing ARA + SM."
    )
    parser.add_argument(
        "input_yaml",
        type=Path,
        help="Path to input YAML (see inputs/samples/ for examples).",
    )
    parser.add_argument(
        "--print",
        action="store_true",
        help="Also echo the brief markdown to stdout after writing the file.",
    )
    args = parser.parse_args()

    if not args.input_yaml.exists():
        print(f"error: input YAML does not exist: {args.input_yaml}", file=sys.stderr)
        return 2

    cfg = load_config()
    input_payload = parse_input(args.input_yaml)
    run_id = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")

    graph = build(cfg)
    initial = init_state(input_payload, cfg, run_id)

    print(
        f"[mpa] starting run_id={run_id} for "
        f"{input_payload.name} @ {input_payload.company}",
        file=sys.stderr,
    )

    final = graph.invoke(initial)

    if args.print:
        sys.stdout.write(final.get("brief_markdown", "(no brief produced)"))
        sys.stdout.write("\n")

    print(f"[mpa] done run_id={run_id}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
