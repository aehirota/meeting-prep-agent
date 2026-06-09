"""
Code-enforced per-brief spend cap. Wraps every API call.

Lifted from signal-monitor's pattern, simplified for MPA's single-company-
per-brief scope. The architectural commitment is the same: rules that matter
are enforced in code, not in prompts. Once total_usd reaches cap_usd, further
calls raise BudgetExceeded.

Charging is OPTIMISTIC — we charge before the call. That makes the cap a
true ceiling (the next call can't push us over) rather than an after-the-fact
accounting tool. If the actual call ends up cheaper than the estimate,
adjust() back-fills the delta.

This is one of MPA's 4 V1 code-enforced clamps:
  1. evidence_traceable    (tools/evidence_verifier.py)
  2. length_compliance     (nodes/critic.py)
  3. talking_point_provenance (nodes/critic.py)
  4. spend_cap             (this file)
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator

from state import SpendLedger


class BudgetExceeded(Exception):
    """Raised when an API call would push total_usd over the per-brief cap."""


@dataclass
class SpendTracker:
    cap_usd: float
    total_usd: float = 0.0
    per_node_usd: dict[str, float] = field(default_factory=dict)
    call_log: list[dict] = field(default_factory=list)

    @contextmanager
    def charge(self, label: str, est_usd: float) -> Iterator["_ChargeHandle"]:
        """Context manager that charges est_usd before yielding.

        - If charging would exceed cap: raise BudgetExceeded BEFORE the
          wrapped call runs.
        - The yielded handle exposes .adjust(actual_usd) so the caller can
          true-up the estimate against the actual cost from the API response.
        """
        projected = self.total_usd + est_usd
        if projected > self.cap_usd:
            raise BudgetExceeded(
                f"Per-brief cap ${self.cap_usd:.2f} would be exceeded by {label} "
                f"(current ${self.total_usd:.4f} + est ${est_usd:.4f})"
            )

        self.total_usd += est_usd
        self.per_node_usd[label] = self.per_node_usd.get(label, 0.0) + est_usd

        handle = _ChargeHandle(self, label, est_usd)
        try:
            yield handle
        finally:
            self.call_log.append(
                {
                    "label": label,
                    "est_usd": est_usd,
                    "actual_usd": handle.actual_usd if handle.actual_usd is not None else est_usd,
                }
            )

    def to_ledger(self) -> SpendLedger:
        return SpendLedger(
            total_usd=round(self.total_usd, 6),
            cap_usd=self.cap_usd,
            halted=False,
            halted_reason=None,
            per_node_usd={k: round(v, 6) for k, v in self.per_node_usd.items()},
        )


@dataclass
class _ChargeHandle:
    """Returned inside `charge`. Caller can `adjust()` to swap the optimistic
    estimate for the actual cost once the API call returns with usage data."""

    tracker: SpendTracker
    label: str
    estimate: float
    actual_usd: float | None = None

    def adjust(self, actual_usd: float) -> None:
        delta = actual_usd - self.estimate
        self.tracker.total_usd += delta
        self.tracker.per_node_usd[self.label] = (
            self.tracker.per_node_usd.get(self.label, 0.0) + delta
        )
        self.actual_usd = actual_usd
