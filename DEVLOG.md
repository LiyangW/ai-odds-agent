# Development Log

This project was built with AI as a coding partner, but the human stayed in control of direction, review, and validation.

I am not a sports bettor and did not come into this project with deep betting domain knowledge. I used AI first to understand the problem itself: what the odds data means, what concepts like implied probability, vig, no-vig pricing, best line, stale lines, and arbitrage mean, and what a useful workflow for analysts should look like. After that, I used AI to help turn that understanding into a working product.

## How I Used AI Tools

My workflow was:

1. Feed the requirement into AI and use it to understand the problem and the expected output.
2. Ask AI for a high-level design.
3. Review and approve that design myself.
4. Let AI implement modules in focused iterations.
5. Verify each module, test each module, and redirect the work when the output was not reliable.

What I delegated to AI:

- requirement breakdown
- high-level design proposals
- implementation
- refactors
- test drafts
- documentation drafts
- prompt iteration

What I owned myself:

- approving the architecture
- verifying deterministic math
- comparing outputs against the requirement
- catching bugs and forcing corrections
- manually reviewing the briefing and chat output
- deciding whether each iteration was acceptable

The most important point is that I did not just let AI finish the whole project and accept the result. I used AI as planner, implementer, and proposer, while I stayed the reviewer and driver.

## What AI Got Wrong And What I Fixed

My first attempt was to ask AI to complete the project end to end. That was fast, but not reliable enough. The result was buggy, inconsistent, and had obvious issues.

After that, I changed strategy and zoomed in on each module separately. That worked much better.

Examples of issues I had to correct:

- early deterministic math was not reliable enough
- test coverage was too shallow at first
- tool orchestration had issues
- browser rendering for the briefing needed improvement
- some LLM outputs were not grounded tightly enough
- streaming and model-compatibility bugs surfaced during live testing
- authentication had to be added later

The deterministic math and analysis layer got the most attention, because those parts should be correct every time and should return the same result every time.

## Prompt Iterations

The prompts evolved in two major ways.

First, my development prompts changed from broad end-to-end requests to smaller, module-by-module iteration. That improved quality significantly.

Second, the runtime agent prompts became stricter. They moved from “generate a useful report” to:

- always use tools before answering
- keep the briefing structured
- mention sportsbook, matchup, and math
- use market median no-vig consensus as the fair-price reference
- avoid unsupported speculation
- admit when data is out of scope

What did not work well:

- broad one-shot implementation prompts
- letting the model summarize too freely

What worked better:

- focused prompts on one module at a time
- strict tool-first behavior
- stronger testing after each iteration

## Key Decisions

### Why OpenAI Codex

I used OpenAI Codex because it is strong for vibe coding and iteration. It was useful both for planning and implementation.

### Why this architecture

I intentionally separated the project into:

- repository layer
- deterministic math and analysis layer
- tool layer
- agent orchestration layer
- UI/API layer

This made it easier to focus on one module at a time, test one module at a time, and keep the math separate from model-generated language.

### Why tool calling

I did not want the model to read the whole dataset as one giant prompt. I wanted narrow, inspectable tools so the model could verify facts instead of guessing.

### Why deterministic math first

The model should explain the analysis, not own the math. If the deterministic calculations are wrong, the entire project is unreliable. That is why I focused most of my review effort on the deterministic components.

## Validation

I tested after every meaningful iteration.

I used:

- `pytest` for automated checks
- targeted tests for math, analysis, tools, streaming, auth, and fallback behavior
- manual review of briefing and chat outputs
- live model testing to verify real behavior, not just local mocks

I did not rely only on automated testing. I manually checked whether the numbers made sense, whether the text matched the numbers, and whether there were any obvious mathematical or logical errors.

## What I Would Improve With More Time

- replace shared credentials with real user accounts and SSO
- ingest live data directly from official or trusted sources instead of a static JSON file
- support scheduled briefing delivery through channels like Slack or WhatsApp
- store and share cached briefings across users through a database-backed backend
- expand value and arbitrage modeling beyond moneylines
- add stronger historical tracking, observability, and persistence

## Summary

The key idea behind my process was simple:

- use AI to understand the problem
- use AI to propose and implement solutions
- verify everything important myself
- iterate until the output is correct and reliable

AI was the accelerator. The human was the reviewer, decision-maker, and quality control layer.