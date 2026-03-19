# Development Log

This log describes how the project was built, how AI tools were used during development, which architectural choices mattered most, and which issues had to be corrected along the way.

## Project Goal

The goal of the project is to build an AI-based odds analysis agent that can:

- inspect a sportsbook slate
- compute real pricing math
- detect suspicious or interesting market conditions
- generate a readable daily briefing
- answer follow-up questions without losing grounding

The important constraint was that the language model should not own the sportsbook math. The model should explain and navigate the analysis, not invent it.

## How I Used AI Tools

- I used an AI coding assistant for scaffolding, file organization, and first-pass UI and documentation work.
- I used AI to accelerate structural work, not to outsource the core pricing logic.
- I used AI to iterate on prompt wording, tool schemas, and fallback behavior.
- I treated AI output as draft material that needed verification, especially around math, agent orchestration, and edge cases.

## What AI Wrote Versus What I Verified

- AI helped generate the first pass of the Flask shell, the UI wiring, and some of the documentation structure.
- I explicitly directed the split between deterministic analysis and the agent layer.
- I verified and corrected the odds formulas, anomaly thresholds, tool contracts, and failure handling.
- I added tests around the math, analysis outputs, tool responses, and agent behavior so the system could be checked repeatedly instead of trusted by inspection.

## Key Engineering Direction

### Deterministic analysis first

My first instinct was to let the model generate a report directly from the raw dataset. I moved away from that quickly. A prompt-only approach makes it too easy for the model to blur together real calculations, assumptions, and narrative.

The current design computes everything important in Python first:

- implied probability
- vig
- no-vig fair probabilities
- fair odds
- stale-line detection
- outlier detection
- arbitrage detection
- sportsbook quality scoring

That gave the project a stable source of truth.

### Tool use instead of one giant prompt

The next major decision was to expose the analysis through tools rather than dumping the full dataset into model context.

The tool set started broad, then became more surgical. The final shape includes both summary tools and focused inspection tools:

- `list_games`
- `get_market_overview`
- `list_flagged_anomalies`
- `list_value_opportunities`
- `list_sportsbook_rankings`
- `get_game_analysis`
- `explain_anomaly`
- `compare_game_consensus`
- `get_best_lines_for_game`
- `inspect_arbitrage`

That makes the model's reasoning easier to inspect and reduces unsupported claims.

### Fallback mode matters

I wanted the project to remain useful even without external API access. The deterministic fallback mode means the app can still:

- generate a briefing
- answer common follow-up questions
- expose a reasoning trace

That also makes testing easier, because the core behavior is available without depending on network calls.

## Prompt Iteration

### Early prompt shape

The early prompts were too open-ended. They encouraged fluent summaries, but they did not force the model to verify each claim with a tool.

### Tightened prompt rules

The prompt strategy moved toward explicit constraints:

- always use tools before answering
- keep sections structured
- cite sportsbook, matchup, and supporting math
- use market median no-vig consensus as the fair-price reference
- avoid unsupported speculation
- say when the data does not support an answer

This made the model less creative in tone, but much more reliable in content.

### Grounding guardrails

After seeing some briefings drift into overly interpretive language, I added another layer beyond prompt wording:

- deterministic post-processing for known bad phrasing
- briefing grounding checks for common failure patterns

That gave the system a final gate before an LLM-generated briefing is accepted.

## Bugs And Corrections

Several issues came from normal iteration, and several came directly from AI-assisted drafts.

### Packaging and environment

- The first `Pipfile` draft used `[source]` instead of `[[source]]`, which broke `pipenv`.

### Tool execution loop

- An early OpenAI tool loop executed tool calls twice per round.
- I corrected it so each tool call is executed once and the result is reused for both trace storage and model feedback.

### Test import path

- Pytest initially failed because the repo root was not on `sys.path`.
- I added a minimal `conftest.py` so tests import cleanly.

### Browser markdown rendering

- The initial markdown rendering in the browser was too weak for headings, lists, and code blocks.
- I tightened the client-side renderer so the generated briefing remained readable.

### Streaming failure behavior

- The streamed chat path could emit partial LLM output, then fail, and still present that partial answer as a successful model response.
- I changed the logic so stream failures fall back cleanly instead of committing an ungrounded partial answer.

### Optimistic provider metadata

- The stream path originally announced `openai:*` before the result was actually known.
- I changed the start event so the UI does not display misleading provider metadata during a failed stream.

### Human-readable game lookup

- In live LLM testing, the model sometimes passed a matchup string such as `Denver Nuggets @ Milwaukee Bucks` instead of the opaque `game_id`.
- I updated the tool layer so human-readable matchups resolve to the canonical game entry.

### Briefing wording drift

- Some generated briefings used language that was too interpretive or internally inconsistent.
- I added sanitizer and grounding checks to remove or block patterns such as:
  - threshold wording that contradicts the actual margins
  - unsupported speculation about injuries or pace
  - implying a single sportsbook defines fair value
  - predictive wording about future line movement that the tools do not support

### Authentication and deployment gating

- The app originally had no access control.
- I added HTTP Basic authentication so the browser UI and protected API routes can be gated with simple deployment credentials while leaving the health check open.

### Model compatibility fix

- Some OpenAI models rejected the explicit `temperature=0.2` override.
- I removed that override from the API wrapper so models like `gpt-5-mini` work without falling back unnecessarily.

## Validation Approach

I validated the project in layers instead of relying on one end-to-end demo.

- Unit tests for odds formulas
- Analysis tests for consensus math, anomalies, arbitrage, and rankings
- Tool tests for structured payloads
- Agent tests for fallback behavior, streaming, and chat continuity
- Deterministic eval cases for briefing structure and key follow-up behaviors
- Live OpenAI checks to verify the real tool-calling path with the configured API key

## Current Tradeoffs

- Value detection is intentionally conservative and focused on moneylines.
- Arbitrage logic currently covers two-way moneylines rather than line-matched spread and total markets.
- Session storage is in-memory, which is fine for a compact project but not durable for production.
- The deterministic fallback chat is narrower than the live LLM experience by design.

## Why The Architecture Looks Like This

Python and Flask were pragmatic choices.

- Python keeps the math and agent orchestration simple.
- Flask keeps the app surface small.
- The project stays in one runtime, which makes debugging easier.

The project is not trying to be a general chat app. It is trying to be a reliable market analysis system with an AI interface on top.

## What I Would Improve With More Time

- Add line-aware value modeling for spreads and totals, not just moneylines.
- Expand arbitrage detection to line-matched spread and total combinations.
- Add richer confidence scoring that combines timestamp freshness, consensus dispersion, and book quality.
- Persist sessions and prior briefings for historical comparison.
- Add scheduled runs and archived market snapshots.
- Replace the lightweight browser markdown renderer with a more formal parser.
- Add a richer evaluation report that compares prompt versions over time.
