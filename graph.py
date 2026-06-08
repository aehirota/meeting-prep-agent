"""
LangGraph wiring for the meeting-prep-agent state machine.

Flow:
    START
      v
    parallel super-step: {loader, invoke_ara, invoke_sm}
      v
    synthesizer
      v
    critic
      v
    [score < threshold AND iter < max_retries] -> synthesizer (re-fire with hint)
    [else] -> compiler -> END

Mirrors signal-monitor's parallel-producer + critic-gap-routing pattern at
the composition layer. Day 1 ships the wiring with a stub synthesizer + stub
critic; Day 2 replaces them with the real implementations.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from nodes import compiler, critic, invoke_ara, invoke_sm, loader, synthesizer
from state import MeetingPrepState


PARALLEL_COMPOSITION = ["loader", "invoke_ara", "invoke_sm"]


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

    # START fans out the parallel composition super-step.
    def route_from_start(_state):
        return [Send(n, _state) for n in PARALLEL_COMPOSITION]

    g.add_conditional_edges(START, route_from_start)

    # All three composition nodes converge into synthesizer.
    for n in PARALLEL_COMPOSITION:
        g.add_edge(n, "synthesizer")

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
