# Known issues — Meeting Prep Agent

Honest disclosure. V1 scope was deliberately cut; this file names what's
deferred and why. Same pattern as
[account-research-agent KNOWN_ISSUES.md](https://github.com/aehirota/account-research-agent/blob/main/KNOWN_ISSUES.md)
and
[signal-monitor KNOWN_ISSUES.md](https://github.com/aehirota/signal-monitor/blob/main/KNOWN_ISSUES.md).

## V1 status: in development

The scaffold is structurally complete. Several nodes are Day-1 stubs that
ship the contract but not the real implementation:

| Component | Status | When real |
|---|---|---|
| `nodes/loader.py` | Real | Day 1 |
| `nodes/invoke_ara.py` | Real (subprocess + schema-pinned) | Day 1 |
| `nodes/invoke_sm.py` | Real (subprocess + schema-pinned) | Day 1 |
| `nodes/synthesizer.py` | **STUB** — returns placeholder sections | Day 2 |
| `nodes/critic.py` | **STUB** — always passes | Day 2 |
| `nodes/compiler.py` | Real (markdown + JSON sidecar) | Day 1 |
| 4 code-enforced clamps | Not implemented | Day 2 |
| Tier 1 eval suite (9 goldens) | Not implemented | Day 2 |
| Tier 2 live smoke | Not implemented | Day 3 |
| Tier 3 replay scoring | Not implemented | Day 3 |

`v1.0` ships only when all five gates pass — see [README.md](README.md).

## Deferred to V1.1

- **Interview-prep variant.** V1 ships sales-prep only. V1.1 will add an
  interview-prep prompt-template variant for shipping briefs alongside job
  applications. Not a state-machine fork — same architecture, different
  prompt + different upstream context bundle.
- **Email delivery via Resend.** V1 writes briefs to disk + stdout only.
  V1.1 wires Resend (same infra pattern as signal-monitor).

## Deferred to V1.2 (only if a real trigger emerges)

- **Calendar-watcher trigger.** A launchd-polled Google Calendar watcher
  that auto-generates briefs N hours before a meeting. Deferred indefinitely:
  there's no current sales pipeline to watch, so building Calendar OAuth +
  polling + dedup before there's a use case for it is fake-demo work. Build
  this only after Phase A lands and the employer has the use case.
- **Gmail MCP auto-fetch for §2 (last-touch context).** V1 accepts a manual
  `prior_context_file` paste. V1.2 will auto-fetch the most recent thread for
  the meeting attendee's domain via Gmail MCP.
- **Notion push of briefs.** Marginal value-add over markdown-file workflow.
  Reconsider after V1.1 ships.
- **SQLite cache** of ARA/SM subprocess results keyed by `(company, sub_agent,
  query_window_hash)` with 24h TTL. Cuts re-run cost. Defer until repeated
  same-company prep becomes a frequent pattern.

## Honest curation disclosures

### Replay scoring is self-graded

The three Tier 3 historical replays (Bellwether, Felipe @ Revert, Saída de
Emergência) are scored by Anderson manually against actual call recall, on a
5-dimension rubric. A hostile reviewer could call this subjective. Mitigation:
the published score includes a **miss list** for each replay — concrete things
the agent failed to surface that would have mattered. "Subjective" only
applies to the score; the miss list is concrete and falsifiable.

### Public samples are aspirational, not validated

The Vercel / Retool / Anthropic samples in `outputs/samples/` are briefs for
**meetings that have not happened**. They demonstrate brief quality and
composition, not predicted-vs-actual accuracy. The replay scorings are where
predicted-vs-actual lives.

### V1 has no cold-outbound replay coverage

Anderson's actual conversation history is warm / advisory / owner-to-owner —
not cold first-touch. The replay triplet covers his real pipeline shapes;
cold-outbound coverage lives in the aspirational samples. This is a known
gap; the trade-off is documented rather than hidden.
