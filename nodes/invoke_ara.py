"""
invoke_ara — composes account-research-agent via subprocess + --json contract.

Pinned to ARA's schema_version 1.0 (set in config.yaml). Schema mismatch
raises SchemaVersionMismatch and aborts the run — explicit upgrade discipline
beats silent breakage.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from state import ARAResult, MeetingPrepState
from tools.subprocess_runner import invoke_sibling_json


def run(state: MeetingPrepState) -> dict:
    cfg = state["config"]
    ara_cfg = cfg["composition"]["ara"]

    ara_path_env = os.environ.get("ARA_REPO_PATH")
    if not ara_path_env:
        raise RuntimeError(
            "ARA_REPO_PATH not set. See .env.example. MPA composes via "
            "subprocess and needs the absolute path to the sibling repo."
        )
    ara_path = Path(ara_path_env)
    if not (ara_path / "run.py").exists():
        raise RuntimeError(
            f"ARA_REPO_PATH={ara_path} does not contain run.py — "
            "is the path correct?"
        )

    domain = state["input"].company
    payload = invoke_sibling_json(
        label="invoke_ara",
        cwd=ara_path,
        args=[domain, "--json"],
        timeout_seconds=ara_cfg["timeout_seconds"],
        expected_schema_version=ara_cfg["schema_version_expected"],
    )

    result = ARAResult(**payload)
    fit_score = result.summary.get("icp_fit", {}).get("score")
    print(
        f"[invoke_ara] {domain} → fit_score={fit_score} "
        f"(schema_version={result.schema_version})",
        file=sys.stderr,
    )
    return {"ara_result": result}
