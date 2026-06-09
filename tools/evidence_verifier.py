"""
Code-enforced evidence_traceable clamp.

For every quoted snippet attached to a source URL in the brief's evidence
registry, fetch the URL and verify the quote appears verbatim in the page text.

This is the same architectural commitment as signal-monitor's evidence_check:
hallucinated quotes attributed to real URLs cannot survive. The LLM cannot
reason its way past this — it's a Python httpx fetch + substring grep.

Failure mode: when any quote can't be verified, EvidenceTraceabilityFailed
is raised. The brief is NOT written to outputs/. Same posture as
signal-monitor: park questionable work, don't ship plausible.

The fetch function is dependency-injected so offline tests (Tier 1 goldens)
can pass a dict-based fake without hitting the network. Production callers
pass `default_fetch` which uses httpx + BeautifulSoup.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Callable

import httpx
from bs4 import BeautifulSoup

from schemas.brief import EvidenceItem


class EvidenceTraceabilityFailed(Exception):
    """Raised when one or more evidence quotes don't match their source URLs.

    Same posture as signal-monitor's evidence_traceable clamp: park
    questionable work, don't ship plausible. The brief is preserved in the
    audit log under .tmp/runs/<run_id>/failed_brief.md but is NOT written to
    outputs/briefs/. Operators can review failed runs and decide whether the
    failure is a real hallucination or a JS-rendered / anti-bot false negative.
    """


@dataclass
class VerifyResult:
    item_id: str
    verified: bool
    reason: str = ""


# Default fetch function — httpx + BeautifulSoup. Tests inject fakes.
FetchFn = Callable[[str], str]


_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def default_fetch(url: str, timeout_seconds: float = 15.0) -> str:
    """Fetch URL, strip HTML to text, collapse whitespace.

    Same browser-style headers as account-research-agent's scraper to avoid
    naive bot detection. Soft-fail on network errors — return empty string so
    the verifier scores the item as unverifiable rather than crashing the run.
    """
    try:
        resp = httpx.get(url, headers=_BROWSER_HEADERS, timeout=timeout_seconds, follow_redirects=True)
        resp.raise_for_status()
    except httpx.HTTPError as e:
        print(f"[evidence_verifier] fetch failed for {url}: {type(e).__name__}: {e}", file=sys.stderr)
        return ""

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator=" ")
    return re.sub(r"\s+", " ", text).strip()


def _normalize_for_match(s: str) -> str:
    """Same normalization on both sides of the substring check. Collapses
    whitespace, lowercases for case-insensitive match.

    Case-insensitive is intentional: many sites render the same text in
    different cases across page sections. Verbatim-substring with relaxed
    case is the right balance for V1."""
    return re.sub(r"\s+", " ", s).strip().lower()


def verify_evidence(
    items: list[EvidenceItem],
    fetch_fn: FetchFn | None = None,
) -> list[VerifyResult]:
    """Verify each item that has both a `quote` and a `source_url`.

    Items without quote or URL are skipped (returned as verified=True) — they're
    not in scope for this clamp. The talking_point_provenance clamp catches
    floating talking points; this clamp catches hallucinated *content*.

    fetch_fn is resolved at call time (not bound to the default at definition
    time) so monkeypatching `evidence_verifier.default_fetch` in tests works
    without having to thread the fake through every call site.
    """
    if fetch_fn is None:
        fetch_fn = default_fetch
    results: list[VerifyResult] = []
    for item in items:
        if not item.quote or not item.source_url:
            results.append(VerifyResult(item_id=item.id, verified=True, reason="no quote/url to verify"))
            continue

        page_text = fetch_fn(item.source_url)
        if not page_text:
            results.append(
                VerifyResult(
                    item_id=item.id,
                    verified=False,
                    reason=f"fetch returned empty for {item.source_url}",
                )
            )
            continue

        if _normalize_for_match(item.quote) in _normalize_for_match(page_text):
            results.append(VerifyResult(item_id=item.id, verified=True))
        else:
            results.append(
                VerifyResult(
                    item_id=item.id,
                    verified=False,
                    reason=(
                        f"quote not found verbatim in {item.source_url} "
                        f"(quote preview: {item.quote[:80]!r})"
                    ),
                )
            )
    return results


def assert_all_verified(results: list[VerifyResult]) -> None:
    """Raise EvidenceTraceabilityFailed if any result is unverified.

    Same posture as signal-monitor: any failure halts the brief. Caller decides
    whether to catch and recover; the default behavior in nodes/critic.py is
    to let it propagate.
    """
    failures = [r for r in results if not r.verified]
    if failures:
        raise EvidenceTraceabilityFailed(
            f"{len(failures)} evidence items failed verification: "
            + "; ".join(f"{r.item_id}: {r.reason}" for r in failures)
        )
