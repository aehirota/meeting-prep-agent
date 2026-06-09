# Known issues — Meeting Prep Agent

Honest disclosure. V1 scope was deliberately cut; this file names what's
deferred and why. Same pattern as
[account-research-agent KNOWN_ISSUES.md](https://github.com/aehirota/account-research-agent/blob/main/KNOWN_ISSUES.md)
and
[signal-monitor KNOWN_ISSUES.md](https://github.com/aehirota/signal-monitor/blob/main/KNOWN_ISSUES.md).

## V1 status: in development

Day 2 complete — synthesizer + critic + all four code-enforced clamps are real.
Tier 1 offline goldens green in CI. Day 3 adds Tier 2 (live smoke) and Tier 3
(manual replay scoring on real call notes).

| Component | Status |
|---|---|
| `nodes/loader.py` | Real (Day 1) |
| `nodes/invoke_ara.py` | Real (subprocess + schema-pinned, Day 1) |
| `nodes/invoke_sm.py` | Real (subprocess + schema-pinned, Day 1) |
| `nodes/synthesizer.py` | **Real** — Sonnet structured output via tool-use (Day 2) |
| `nodes/critic.py` | **Real** — 3 code-enforced clamps + 2 Sonnet-judged dims (Day 2) |
| `nodes/compiler.py` | Real (markdown + JSON sidecar, Day 1) |
| Clamp 1: `evidence_traceable` | **Real** — httpx fetch + substring match (Day 2) |
| Clamp 2: `length_compliance` | **Real** — word-count vs 300-650 band (Day 2) |
| Clamp 3: `talking_point_provenance` | **Real** — every TP must cite a valid evidence_id (Day 2) |
| Clamp 4: `spend_cap` | **Real** — `SpendTracker` charges optimistically (Day 2) |
| Tier 1 eval suite (6 goldens — 3 replays + 3 edge cases) | **Real** — 22/22 tests pass in 180ms; the hallucinated-quote test confirms the clamp clamps (Day 2) |
| Tier 1 public sample fixtures (Vercel/Retool/Anthropic) | Not implemented; rolled into Tier 2 live smoke instead — fixturing live LLM output for goldens is high-maintenance with low signal-over-Tier-2 |
| Tier 2 live smoke | Implemented Day 3 — full pipeline run against Retool + Vercel + Anthropic; briefs published in `outputs/samples/` |
| Tier 3 replay scoring | **Not shipped in V1.** Rationale below. |

`v1.0` ships only when all five gates pass — see [README.md](README.md).

## Tier 3 replay scoring — why it's not in V1

The original V1 plan included Tier 3: run MPA against three historical
engagements (Bellwether Coffee, Felipe @ Revert, Saída de Emergência) where
Anderson was in the room, then score the generated brief against actual call
recall on a 5-dimension rubric (signal accuracy, talking point landing,
objection prediction, open line, miss list).

**Why it's not shipped:** Anderson doesn't have written notes or transcripts
from those engagements at sufficient depth to do a credible
predicted-vs-actual comparison months after the fact. Forcing memo-writing
from fuzzy recall would produce low-signal scores that wouldn't hold up as
portfolio artifact. Better to disclose the gap than fake the data.

**What stands in for it:**
- The three replay fixtures remain in `evals/fixtures/` as Tier 1 goldens —
  they exercise the clamps against realistic content, just without the
  predicted-vs-actual comparison.
- Live samples on Vercel, Retool, and Anthropic (Anderson's actual Phase A
  targets) are published in `outputs/samples/` — these are forward-looking
  briefs where brief quality stands on its own merit, no comparison required.

**What this gives up:** the "predicted vs actual" portfolio narrative is the
strongest version of the case study. V1 ships without it. A future V2 with
Anderson's then-current pipeline + real notes from the moment could revisit
this if the proof becomes load-bearing for a specific Phase A loop.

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

## V1 sample fidelity disclosure (Vercel "Jeanne Grosser")

The published Vercel sample brief in `outputs/samples/vercel.md` contains a
factual error in its ICP evidence: pitch hook `icp_3` reads "COO Jeanne
Grosser (ex-Stripe CBO)" — Vercel's COO is actually Lindsey Grosser. The
input YAML correctly names Lindsey, and the synthesizer's §5 talking points
correctly use Lindsey (it pulls from the input). But the icp evidence
inherited from the Account Research Agent's subprocess output retains the
wrong first name.

This is a real-world demonstration of an architectural limitation:
**subprocess composition propagates upstream factual errors without
independent verification.** MPA's `evidence_traceable` clamp verifies §4
signal quotes against live URLs (it caught zero hallucinations in the live
run), but it does not re-verify ARA's pitch hook prose — that prose is
generated reasoning, not URL-attributed quotes.

**Why we left this in the public sample:**
- It's a genuine portfolio demonstration of where MPA's clamps DO and DO NOT
  reach. Pretending the brief is perfect would misrepresent the design.
- The synthesizer correctly resolved the conflict in §5 (used Lindsey from
  input, not Jeanne from ARA evidence) — so the brief's "what to say"
  layer is still right.
- A V1.1 enhancement could add a name-consistency check between input + ARA
  evidence; flagged as `KNOWN_ISSUES` candidate for the next iteration.

**For real meetings**, edit the brief before using. The rep is the last
human check; MPA is not.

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
