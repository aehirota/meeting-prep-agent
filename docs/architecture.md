# Architecture

## State machine

```
                           START
                             |
              +--------------+----------------+
              v                               v
           loader                        invoke_ara
       (parse YAML +                    (subprocess
        prior_context)                   to ARA repo;
              |                          schema_version
              |                          pinned to 1.0)
              |                               |
              |                               v
              |                          invoke_sm
              |                       (subprocess to SM
              |                        repo; --only <domain>
              |                        + --json; schema_version
              |                        pinned to 1.0)
              |                               |
              +---------------+---------------+
                              v
                        synthesizer
                   (Sonnet 4.6 structured
                    tool-use; emits §5/§6/§7
                    SynthesizedSections)
                              |
                              v
                          critic
                  (3 code-enforced clamps:
                   evidence_traceable
                   length_compliance
                   talking_point_provenance
                   +
                   2 Sonnet-judged dims:
                   recency_genuine
                   actionability)
                              |
              [all dims >= min]   [some dim < min AND iter < max_retries]
                       v                              v
                   compiler                      synthesizer
                  (markdown                    (re-fired with
                   + JSON sidecar)              critic hint)
                       v
                      END
```

## Why ARA and SM run sequentially, not in parallel

ARA + SM each fan out their own parallel super-steps internally — ARA has
`{scraper, web_enricher} → {icp_extractor, gtm_maturity}`; SM has six parallel
producers. Firing ARA + SM at the same time means up to 10+ concurrent
Anthropic API calls in the first minute.

On Anthropic Tier 1 (50k Haiku input-tokens/min, 30k Sonnet input-tokens/min),
this reliably triggers 429 rate-limit errors during the Haiku extractor pass.

The fix is sequential composition at the MPA graph layer: `invoke_ara` runs
its full critic loop before `invoke_sm` starts. Total wall-clock 90s → 150s,
but the run completes deterministically.

This is the same **code-over-prompt** pattern applied to rate limits, repeated
across the trilogy:

| Repo | Code-enforced rate-limit guard |
|---|---|
| account-research-agent | `tools/anthropic_client.py` — `max_retries=5` + concurrency semaphore |
| signal-monitor | `tools/anthropic_client.py` — `threading.BoundedSemaphore(N)` clamp |
| meeting-prep-agent | `graph.py` — serial composition at the LangGraph layer |

Different scope (intra-process vs. inter-subprocess), same architectural
commitment: **rate limits are enforced in code, not in operator prudence.**

On Tier 2+ this could be parallelized again: bump `ANTHROPIC_MAX_CONCURRENT`
in `.env` and revert the `COLD_START_PARALLEL` list in `graph.py` to include
`invoke_sm`. The decision is reversible; the architecture documents the
trade-off.

## Four code-enforced clamps

The V1 clamps are pure Python — the LLM cannot reason past them:

| Clamp | Where | What it does | Failure mode |
|---|---|---|---|
| `evidence_traceable` | `tools/evidence_verifier.py` | `httpx` fetch + verbatim substring match per signal quote | Raises `EvidenceTraceabilityFailed` — brief NOT shipped |
| `length_compliance` | `nodes/critic.py` | Word-count vs 300-650 band | Emits `CriticGap` with concrete word delta; synthesizer re-fired |
| `talking_point_provenance` | `nodes/critic.py` | Every §5 talking point must cite at least one evidence_id from the registry | Emits `CriticGap` listing invalid IDs; synthesizer re-fired |
| `spend_cap` | `tools/spend_tracker.py` | Per-brief cap (default $0.50); optimistic charging | Raises `BudgetExceeded` before the offending call runs |

## Pre-outbound stack

MPA is the third repo in a three-stage composition:

| Repo | Answers | Output contract |
|---|---|---|
| [account-research-agent](https://github.com/aehirota/account-research-agent) (ARA) | Who fits | JSON via `python run.py <domain> --json` |
| [signal-monitor](https://github.com/aehirota/signal-monitor) (SM) | When to act | JSON via `python run.py --only <domain> --json` |
| **meeting-prep-agent** (MPA) | What to say | Markdown + JSON sidecar via `python run.py <input.yaml>` |

The three repos are **modular, not coupled** — MPA composes ARA + SM via
subprocess + the stable JSON contracts each sibling exposes from v1.1.0+.
Neither sibling depends on MPA; MPA pins to specific sibling tags and refuses
to proceed if a sibling returns a schema_version it wasn't built against.

A future repo can compose the same way — the contract is the CLI, not
the Python imports.
