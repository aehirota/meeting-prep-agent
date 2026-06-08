"""
Shared subprocess runner for invoking sibling agents (ARA, SM) via their
--json contract. Handles timeout, schema_version pinning, and stderr capture.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


class SubprocessFailure(Exception):
    """Sibling subprocess exited non-zero or returned malformed JSON."""


class SchemaVersionMismatch(Exception):
    """Sibling returned a schema_version MPA wasn't pinned against.

    Bump the pinned tag in config.yaml only after auditing the schema diff.
    Refusing to proceed on mismatch is the architectural commitment to
    schema-stability discipline.
    """


def invoke_sibling_json(
    *,
    label: str,
    cwd: Path,
    args: list[str],
    timeout_seconds: int,
    expected_schema_version: str,
) -> dict[str, Any]:
    """Run a sibling agent CLI in --json mode and parse its stdout payload.

    The sibling's diagnostic prints go to stderr (per the contract documented
    in their respective docs/json-api.md); stdout is pure JSON.

    Raises:
      SubprocessFailure: non-zero exit, JSON parse error, or timeout.
      SchemaVersionMismatch: payload's schema_version != expected_schema_version.
    """
    # Use the sibling's own venv python if possible; fall back to current interpreter.
    venv_python = cwd / ".venv" / "bin" / "python"
    python = str(venv_python) if venv_python.exists() else sys.executable

    cmd = [python, "run.py", *args]
    print(f"[{label}] subprocess: {' '.join(cmd)} (cwd={cwd})", file=sys.stderr)

    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise SubprocessFailure(
            f"{label} subprocess timed out after {timeout_seconds}s"
        ) from e

    if result.returncode != 0:
        raise SubprocessFailure(
            f"{label} subprocess exited {result.returncode}; "
            f"stderr tail: {result.stderr[-800:] if result.stderr else '(empty)'}"
        )

    if not result.stdout.strip():
        raise SubprocessFailure(f"{label} subprocess produced empty stdout")

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise SubprocessFailure(
            f"{label} subprocess stdout was not valid JSON: {e}. "
            f"First 400 chars: {result.stdout[:400]}"
        ) from e

    schema = payload.get("schema_version")
    if schema != expected_schema_version:
        raise SchemaVersionMismatch(
            f"{label} returned schema_version={schema!r}, "
            f"expected {expected_schema_version!r}. "
            f"Bump the pinned tag in config.yaml after auditing the diff."
        )

    return payload
