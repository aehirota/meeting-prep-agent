"""
Pydantic models for evidence items composed into the brief.

Evidence items have stable IDs (icp_<n>, signal_<n>) that the
talking_point_provenance clamp uses to verify §5 talking points trace
back to either ICP fit reasoning or buying-window signals.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class EvidenceItem(BaseModel):
    """A single piece of evidence the brief can reference by ID.

    Built by the loader/composition layer after ARA + SM return. Each item gets
    a stable ID like 'icp_1' or 'signal_3' that talking points reference.
    """

    id: str = Field(description="Stable ID; convention: 'icp_<n>' or 'signal_<n>'")
    kind: Literal["icp", "signal", "context"]
    summary: str = Field(description="One-line description used in the brief")
    quote: Optional[str] = Field(
        default=None,
        description="Verbatim quote from source_url (required for clamp verification "
        "on signal-kind items; optional for icp-kind which already came pre-verified).",
    )
    source_url: Optional[str] = None
    extra: dict = Field(
        default_factory=dict,
        description="Type-specific fields (signal_date, fit_score, etc.)",
    )
