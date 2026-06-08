# Meeting Prep Agent

> Pre-meeting brief generator. Third repo in the [pre-outbound stack](#the-pre-outbound-stack) — composes [account-research-agent](https://github.com/aehirota/account-research-agent) and [signal-monitor](https://github.com/aehirota/signal-monitor) via subprocess.

**V1 in development** — full README ships at v1.0 tag. See [CLAUDE.md](CLAUDE.md) for the current spec.

## What it does

Takes a calendar event (or `{name, company, meeting_datetime}` YAML) and emits a 1-page sales-prep brief with:

1. Header — who, when, meeting type
2. Last-touch context (optional)
3. ICP fit — from `account-research-agent`
4. Why now — buying-window signals from `signal-monitor`
5. Talking points — 3, each provenance-linked to §3/§4 evidence
6. Likely objections — 2-3 with response stubs
7. Open with — single sentence

Four code-enforced clamps: `evidence_traceable`, `length_compliance`, `talking_point_provenance`, `spend_cap`. The LLM cannot talk its way past any of them.

## The pre-outbound stack

| Repo | Answers | Status |
|---|---|---|
| [account-research-agent](https://github.com/aehirota/account-research-agent) | Who fits | v1.1.0 (JSON contract) |
| [signal-monitor](https://github.com/aehirota/signal-monitor) | When to act | v1.1.0 (JSON contract) |
| **meeting-prep-agent** (this repo) | What to say | V1 in development |

Same architectural pattern across all three: LangGraph state machine, critic-driven self-correction, code-enforced rules over prompt-asked-nicely rules.

## Status

V1 in development. Tag `v1.0` ships when all five gates pass:
1. 6/6 Tier 1 goldens green in CI
2. Tier 2 live smoke passes against ≥1 public sample
3. 3/3 Tier 3 replay scorings published in `outputs/replays/`
4. README + KNOWN_ISSUES + tool page live
5. Public sample briefs (Vercel, Retool, Anthropic) published in `outputs/samples/`

## License

MIT. See [LICENSE](LICENSE).
