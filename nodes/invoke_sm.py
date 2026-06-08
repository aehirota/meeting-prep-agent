"""
invoke_sm — composes signal-monitor via subprocess + --json contract.

Uses `--only <domain>` to scope SM's normally-weekly watchlist run to the
single company we're prepping a meeting for. SM's --json implies --dry-run
so no email side effect.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from state import MeetingPrepState, SMResult
from tools.subprocess_runner import invoke_sibling_json


def run(state: MeetingPrepState) -> dict:
    cfg = state["config"]
    sm_cfg = cfg["composition"]["sm"]

    sm_path_env = os.environ.get("SM_REPO_PATH")
    if not sm_path_env:
        raise RuntimeError(
            "SM_REPO_PATH not set. See .env.example. MPA composes via "
            "subprocess and needs the absolute path to the sibling repo."
        )
    sm_path = Path(sm_path_env)
    if not (sm_path / "run.py").exists():
        raise RuntimeError(
            f"SM_REPO_PATH={sm_path} does not contain run.py — "
            "is the path correct?"
        )

    domain = state["input"].company
    extra_args = list(sm_cfg.get("extra_args", []))
    payload = invoke_sibling_json(
        label="invoke_sm",
        cwd=sm_path,
        args=["--only", domain, "--json", *extra_args],
        timeout_seconds=sm_cfg["timeout_seconds"],
        expected_schema_version=sm_cfg["schema_version_expected"],
    )

    result = SMResult(**payload)
    print(
        f"[invoke_sm] {domain} → {result.signals_count} signals "
        f"(spend=${result.spend_total_usd:.3f}, schema_version={result.schema_version})",
        file=sys.stderr,
    )
    return {"sm_result": result}
