# Meeting Prep Agent — project context for Claude Code

## What this is

A LangGraph agent that takes a calendar event (or `{name, company, meeting_datetime}` YAML) and produces a 1-page pre-meeting brief by composing two sibling agents via subprocess:

- [account-research-agent](https://github.com/aehirota/account-research-agent) (ARA) — answers "who fits"
- [signal-monitor](https://github.com/aehirota/signal-monitor) (SM) — answers "when to act"
- **meeting-prep-agent** (MPA, this repo) — answers "what to say"

Together: the **pre-outbound stack**. Three MIT repos, three tool pages, one architectural thesis. Same pattern: LangGraph state machine + critic-driven self-correction + **code-enforced rules over prompt-asked-nicely rules**.

## Architectural through-line (do not deviate without documenting why)

This is the **fourth** of Anderson's shipped agentic systems. The portfolio thesis depends on architectural coherence across all four:

| Pattern | account-research-agent | blog-autopilot | signal-monitor | meeting-prep-agent |
|---|---|---|---|---|
| Producer + critic gate | ✓ critic emits typed Gaps | ✓ critic blocks bad posts | ✓ per-signal critic with hard threshold | ✓ 5-dim critic with 3 code-enforced clamps |
| Code-enforced rule layer | ✓ disqualifier clamp | ✓ length compliance | ✓ evidence_traceable clamp | ✓ evidence_traceable + length + talking_point_provenance + spend_cap |
| LangGraph state machine + `Send` re-dispatch | ✓ `Gap.target_node` | — | ✓ orchestrator routes failed types to fallback | ✓ orchestrator re-fires synthesizer on critic gap |
| Modular composition | (standalone) | (standalone) | not coupled to ARA | composes ARA + SM via subprocess (zero Python coupling) |

When making implementation decisions: **match the pattern, don't reinvent.** If something here looks different from the siblings without a documented reason, that's a smell.

## V1 scope (locked via grill-me 2026-06-07)

- **Brief contract**: 7 sections, 350-650 words, sales-prep only. Interview-prep variant deferred to V1.1.
- **Meeting-type focus**: V1 handles sales/consulting prep only. The brief is for a rep who will be in the room.
- **Demo strategy**: hybrid. Historical replays (warm conversations Anderson was in the room for) + public samples (cold first-touch on Phase A targets — Vercel, Retool, Anthropic).
- **Replay triplet**: Bellwether (advisory judgment), Felipe @ Revert (warm prior-client re-engagement), Saída de Emergência (owner-to-owner). Anderson was in the room for all three; ROK Spa/Lee Oberg ruled out because those were Am-Finn's sales team's calls.

## Brief contract (V1, locked)

7 sections, 350-650 words, code-clamped:

| § | Section | Source | Skips if |
|---|---|---|---|
| 1 | Header (name, role, company, meeting time/type) | input YAML | — |
| 2 | Last-touch context | manual `prior_context_file` paste in V1; Gmail MCP deferred to V1.2 | no prior context provided |
| 3 | ICP fit (score + reasoning + override if applicable) | ARA via subprocess | — |
| 4 | Why now (2-4 dated, sourced signals) | SM via subprocess | renders as "no buying-window signals — lead with discovery" if zero |
| 5 | Talking points (exactly 3, each tagged to §3/§4 evidence ID) | synthesizer (Sonnet) | — |
| 6 | Likely objections (2-3 with response stubs) | synthesizer (Sonnet) | — |
| 7 | Open with (single sentence) | synthesizer (Sonnet) | — |

## Four code-enforced clamps (non-negotiable)

1. **`evidence_traceable`** — every quote in §3/§4 must verbatim-match its source URL (Python httpx fetch + grep). Lifted from SM. The LLM cannot talk its way past it.
2. **`length_compliance`** — total brief 350-650 words. Compiler raises `LengthClampFailed` outside band. Lifted from blog-autopilot.
3. **`talking_point_provenance`** — every §5 talking point must reference at least one §3 or §4 evidence item by ID. No floating talking points. Code-checked at compile time, not just prompt-asked.
4. **`spend_cap`** — per-brief budget cap (default $0.50). `SpendTracker` (lifted from SM) wraps every API call; raises `BudgetExceeded` before the next call would push over.

## Five critic dimensions (all ≥ 7 to pass)

- `evidence_traceable` (0 or 10, code-enforced)
- `talking_point_provenance` (0 or 10, code-enforced)
- `length_compliance` (0 or 10, code-enforced)
- `recency_genuine` — are §4 signals actually within their type's recency window?
- `actionability` — could a rep lead with §5 verbatim? Are §6 responses specific enough?

## Composition contract

**Subprocess invocation** of ARA + SM (not library import). Preserves "modular not coupled" thesis. The siblings are CLIs that emit machine-readable JSON via `--json` flags shipped in their v1.1.0 releases.

```python
# ARA
subprocess.run(
    ["python", "run.py", "vercel.com", "--json"],
    cwd=ARA_REPO_PATH, capture_output=True, timeout=180
)
# SM (single-company, dry-run, JSON)
subprocess.run(
    ["python", "run.py", "--only", "vercel.com", "--json"],
    cwd=SM_REPO_PATH, capture_output=True, timeout=120
)
```

Each call returns a JSON payload with `schema_version`. MPA pins to `schema_version: "1.0"` and refuses to proceed on schema bumps it wasn't built against.

## Eval discipline (V1 ship gate)

Three tiers:

- **Tier 1 — offline replay tests** ($0, every commit, CI gate): 9 fixtures (3 replays + 3 public samples + 3 edge-case clamp tests). Hallucinated-quote fixture MUST fail the `evidence_traceable` clamp — if it ever passes, the architectural commitment is broken.
- **Tier 2 — live composition smoke** (~$0.50, manual pre-release): one real subprocess composition against a public target.
- **Tier 3 — replay scoring** (~$1.50 total, manual once per release): each of the 3 replays scored on a 5-dim rubric (signal accuracy, talking-point landing, objection prediction, open line, miss list). Published in `outputs/replays/<target>/score.md`.

## File layout

```
state.py             Pydantic state schema (MeetingPrepState, Critique, etc.)
graph.py             LangGraph wiring
run.py               CLI entrypoint
config.yaml          brief contract + sibling composition + model + critic config
schemas/             Pydantic models for brief sections
prompts/             system prompts as .md files (version-controlled)
nodes/               one file per LangGraph node
  loader.py            parse input YAML, load prior_context
  invoke_ara.py        subprocess wrapper for ARA
  invoke_sm.py         subprocess wrapper for SM
  synthesizer.py       Sonnet synthesis of §5/§6/§7
  critic.py            5-dim scoring with 3 code-enforced clamps
  compiler.py          assembles brief markdown + JSON sidecar
tools/               shared clients (subprocess runner, Anthropic SDK wrapper)
evals/               Tier 1 fixtures + replay scaffolds
outputs/             brief outputs (gitignored content; .gitkeep preserves dirs)
  briefs/              normal runs
  samples/             published public samples (Vercel/Retool/Anthropic)
  replays/             published Tier 3 replay scorings
inputs/              input YAML files (gitignored except samples/)
.tmp/runs/           per-run audit dumps
```

## What this is NOT

- Not a real-time concierge. The brief is generated on demand from a YAML input.
- Not a calendar-watcher in V1. CLI-only. Calendar auto-trigger deferred to V1.2 (only build if a real trigger emerges — see `KNOWN_ISSUES.md`).
- Not coupled to ARA or SM via Python imports. The three tools compose via subprocess + JSON. Each can be run independently.
- Not multi-tenant. V1 is single-user, single-machine. Productization is Phase B.

## See also

- [docs/architecture.md](docs/architecture.md) — full state-machine walkthrough
- [KNOWN_ISSUES.md](KNOWN_ISSUES.md) — honest curation disclosure (V1 limits, deferred features)
- [outputs/replays/](outputs/replays/) — Tier 3 replay scoring per target
- [account-research-agent/docs/json-api.md](https://github.com/aehirota/account-research-agent/blob/main/docs/json-api.md) — ARA JSON contract
- [signal-monitor/docs/json-api.md](https://github.com/aehirota/signal-monitor/blob/main/docs/json-api.md) — SM JSON contract
