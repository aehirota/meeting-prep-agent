"""
LangGraph wiring for the meeting-prep-agent state machine.

Flow:
    START -> loader -> invoke_ara -> invoke_sm -> synthesizer -> critic
                                                                    |
              compiler <- [pass]                                    |
                |        [fail AND iter < max_retries] -> synthesizer
                v
               END

# Sequential composition (architectural decision, not a hack)

ARA and SM each fan out their OWN parallel super-steps internally — ARA's
{scraper, web_enricher} → {icp_extractor, gtm_maturity}; SM's six producers.
Firing ARA + SM concurrently — even via the LangGraph parallel super-step —
means up to 10+ concurrent Anthropic API calls in the first minute.

On Anthropic Tier 1 (50k Haiku input-tokens/min, 30k Sonnet input-tokens/min),
this reliably triggers 429s during the Haiku extractor pass. Even sequential-
with-loader-parallel had a topology bug: mixing Send-dispatched and static-
edge predecessors caused synthesizer to fire before invoke_sm completed.

Going fully sequential is the right call: loader → ARA → SM → synth. Total
wall-clock ~3 minutes; deterministic; respects rate limits without operator
intervention. Loader's parallelism saved <5 seconds and added topology
fragility.

This is the same code-over-prompt pattern applied to rate limits:
- account-research-agent: SDK-layer max_retries + concurrency semaphore
- signal-monitor:          threading.BoundedSemaphore clamp
- meeting-prep-agent:      graph-layer serial composition

Different scope (intra-process vs. inter-subprocess), same architectural
commitment: rate limits are enforced in code, not in operator prudence.

On Tier 2+ this could be parallelized again — but the cost of running serially
is small enough that "leave it sequential and bump max_retries" is the
likely play even after upgrade.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from nodes import compiler, critic, invoke_ara, invoke_sm, loader, synthesizer
from state import MeetingPrepState


def _hint_for_synthesizer(state: MeetingPrepState) -> str | None:
    """Return the hint from the first critic gap (only synthesizer is a
    re-fireable target in V1)."""
    crit = state.get("critique")
    if not crit or not crit.gaps:
        return None
    return crit.gaps[0].hint


def build(config: dict):
    """Compile the LangGraph state machine.

    Note: the `config` dict is the parsed config.yaml; threaded into state
    by run.py so individual nodes can read e.g. config.critic.min_per_dimension
    without recomputing.
    """
    g = StateGraph(MeetingPrepState)

    g.add_node("loader", loader.run)
    g.add_node("invoke_ara", invoke_ara.run)
    g.add_node("invoke_sm", invoke_sm.run)

    def synth_node(state):
        return synthesizer.run(state, hint=_hint_for_synthesizer(state))

    g.add_node("synthesizer", synth_node)
    g.add_node("critic", critic.run)
    g.add_node("compiler", compiler.run)

    # Fully sequential composition: START → loader → ARA → SM → synthesizer.
    # Rate-limit-safe and deterministic; see module docstring for trade-offs.
    g.add_edge(START, "loader")
    g.add_edge("loader", "invoke_ara")
    g.add_edge("invoke_ara", "invoke_sm")
    g.add_edge("invoke_sm", "synthesizer")

    g.add_edge("synthesizer", "critic")

    max_retries = config["critic"]["max_retries"]

    def route_after_critic(state):
        crit = state.get("critique")
        if not crit:
            # Should not happen — critic always writes one. Fail loud.
            raise RuntimeError("critic node returned no critique to state")
        if crit.passed:
            return [Send("compiler", state)]
        if crit.iteration > max_retries:
            # Out of retries; ship anyway with the failure noted in critique.
            return [Send("compiler", state)]
        # Critic gap with retries remaining → re-fire synthesizer.
        return [Send("synthesizer", state)]

    g.add_conditional_edges("critic", route_after_critic)
    g.add_edge("compiler", END)

    return g.compile()
