"""
Loader node — parses the input YAML and loads prior_context if present.

This runs in the same super-step as invoke_ara + invoke_sm. It writes
prior_context_text into state via the _last_non_none reducer.

The input YAML itself is parsed in run.py before the graph is invoked,
so this node only handles the file-reading side effect for prior context.
"""

from __future__ import annotations

import sys
from pathlib import Path

from state import MeetingPrepState


def run(state: MeetingPrepState) -> dict:
    inp = state["input"]
    if not inp.prior_context_file:
        print("[loader] no prior_context_file — §2 will be omitted from brief", file=sys.stderr)
        return {"prior_context_text": None}

    path = Path(inp.prior_context_file)
    if not path.exists():
        # Loud failure: a missing prior_context_file is a user error, not a
        # silent skip. The brief will be wrong without it.
        raise FileNotFoundError(
            f"prior_context_file does not exist: {path}. "
            "Either remove the field from your input YAML or fix the path."
        )

    text = path.read_text()
    print(f"[loader] loaded prior_context ({len(text)} chars) from {path}", file=sys.stderr)
    return {"prior_context_text": text}
