# Betstamp AI Odds Agent

Betstamp AI Odds Agent is an AI-assisted market monitoring system for sportsbook pricing.

It loads a slate of odds, runs deterministic pricing math, flags stale or abnormal lines, ranks sportsbooks by pricing quality, and produces a daily briefing that can be reviewed in a browser. After the briefing is generated, you can ask follow-up questions in chat and inspect the tool trace used to answer them.

## Introduction

If you do not have a betting background, the problem can be understood like this:

- Multiple sportsbooks publish prices for the same games.
- Those prices imply probabilities about what the market thinks will happen.
- Some books update slower than others or drift away from the broader market.
- Analysts want to know where the data looks unreliable, where a price may be misaligned, and where the best line is available.

This project automates that workflow.

The system does not let the language model invent sportsbook math. All pricing calculations are done in Python first. The model is used as an interface layer that asks tools for structured facts, then turns those facts into a readable market briefing or a grounded answer to a follow-up question.

## What The Agent Does

- Loads the local NBA sample dataset from JSON.
- Converts American odds into implied probabilities.
- Computes vig, no-vig fair probabilities, fair odds, and best available lines.
- Flags stale lines by comparing each book timestamp to the market median timestamp for the same game.
- Flags outlier moneyline prices and outlier total lines versus market consensus.
- Detects cross-book moneyline arbitrage opportunities.
- Ranks sportsbooks using average vig plus penalties for stale or anomalous pricing.
- Generates a structured briefing with market overview, anomalies, value opportunities, arbitrage, and book rankings.
- Supports follow-up chat with explicit tool use and visible traces.

## Technical Features

The project is implemented as a small set of cooperating parts rather than one large prompt.

- Deterministic odds engine: all sportsbook math is computed in Python before any model writes a sentence.
- Tool-calling AI agent: the model queries structured tools such as `explain_anomaly` or `inspect_arbitrage` instead of reading the whole dataset as raw text.
- Grounded daily briefing: the generated report is forced into stable sections and checked for unsupported wording before it is accepted.
- Follow-up chat over the same analysis state: questions are answered against the active briefing session instead of starting from scratch each time.
- Live reasoning trace: the UI shows which tools were called and what data slices were returned.
- Fallback mode: if the model is unavailable, the app still produces a deterministic briefing and deterministic follow-up answers.
- Streaming support: chat responses can be delivered incrementally rather than waiting for the full answer.
- Basic access control: the app can be protected with HTTP Basic authentication so it is not publicly usable without credentials.
- Test and eval coverage: the project includes both low-level math tests and higher-level agent behavior checks.

## How A Request Flows Through The System

Someone with no prior context can think of the implementation in this order:

1. A browser request hits the Flask server.
2. The server loads the odds data through the repository layer.
3. The analysis layer computes the market facts: probabilities, vig, fair odds, stale lines, outliers, rankings, and arbitrage.
4. The tool layer exposes those facts in small pieces the model can query safely.
5. The agent either:
   - asks the model to call tools and write a grounded answer, or
   - uses the deterministic fallback renderer if the model is unavailable.
6. The server returns the final briefing or chat answer to the UI, along with a tool trace.

That means the system uses the model for explanation and interaction, but not as the source of truth for the actual numbers.

## High-Level Design

The system is split into a deterministic analysis core and an agent layer.

- The deterministic core owns the math and the business rules.
- The tool layer exposes small, focused queries over that deterministic state.
- The agent uses those tools to generate a briefing or answer a follow-up question.
- The web app displays the result and the reasoning trace.

```mermaid
flowchart TD
    A["Odds JSON Dataset"] --> B["Repository Layer"]
    B --> C["Deterministic Analysis Engine"]
    C --> D["Tool Registry"]
    D --> E["LLM Agent"]
    C --> F["Deterministic Reporting Fallback"]
    E --> G["Flask API"]
    F --> G
    G --> H["Single-Page Web UI"]
    E --> I["Tool Trace"]
    I --> H
```

## System Architecture

### 1. Data Layer

The repository loads the JSON file and groups rows by game.

- Input: sportsbook rows with teams, prices, markets, and timestamps
- Output: structured per-game access for analysis and tools

Main file: `app/repository.py`

### 2. Deterministic Analysis Layer

This layer performs all odds math and market logic.

It computes:

- implied probabilities from American odds
- two-way vig
- no-vig fair probabilities
- consensus fair odds
- stale-line detection
- price outlier detection
- arbitrage detection
- sportsbook quality rankings

Main files:

- `app/odds_math.py`
- `app/analysis.py`

### 3. Tool Layer

The tool registry exposes narrow functions over the analysis state so the agent can ask specific questions instead of consuming the entire dataset in one prompt.

Examples:

- `list_flagged_anomalies`
- `list_value_opportunities`
- `get_game_analysis`
- `explain_anomaly`
- `compare_game_consensus`
- `inspect_arbitrage`

Main file: `app/tools.py`

### 4. Agent Layer

The agent orchestrates briefing generation and follow-up chat.

- In LLM mode, it calls tools, collects structured results, and returns grounded markdown.
- In fallback mode, it renders a deterministic briefing and deterministic follow-up answers.
- In both modes, the UI can show the reasoning trace.

Main files:

- `app/agent.py`
- `app/llm.py`
- `app/reporting.py`

### 5. Web Layer

The web app is intentionally small.

- `POST /api/briefing` generates a briefing
- `POST /api/chat` answers a follow-up question
- `POST /api/chat/stream` streams a follow-up answer
- `GET /api/health` returns a health check

Main files:

- `app/main.py`
- `app/templates/index.html`
- `app/static/app.js`
- `app/static/styles.css`

### 6. Evaluation Layer

The project includes both unit tests and a deterministic agent eval harness.

- Math tests verify pricing formulas.
- Analysis tests verify anomaly detection, arbitrage, rankings, and consensus calculations.
- Tool tests verify structured tool responses.
- Agent evals verify that the system can produce the expected briefing and follow-up behaviors.

Main files:

- `tests/`
- `app/evals.py`

## Implementation Walkthrough

For a reader who wants to understand the actual implementation without digging through every file, the core runtime works like this:

### Briefing generation

- The frontend calls `POST /api/briefing`.
- Flask routes that request into `OddsAgentService`.
- `OddsAgentService` builds a deterministic analysis snapshot from the repository and analysis layers.
- If an OpenAI API key is configured, the agent sends a prompt plus tool schemas to the model.
- The model calls tools like `get_market_overview`, `list_flagged_anomalies`, and `list_sportsbook_rankings`.
- Tool results are returned to the model, which writes the final markdown briefing.
- The server returns the briefing, model metadata, and tool trace to the UI.

### Follow-up chat

- The frontend calls `POST /api/chat` or `POST /api/chat/stream`.
- The agent keeps the active briefing session in memory.
- The model gets the prior briefing, recent conversation, and the same tool set.
- It can inspect one game, anomaly, or arbitrage spot at a time instead of recomputing everything itself.

### Fallback behavior

- If no API key is set, or the API call fails, the app switches to local deterministic reporting.
- The fallback still uses the same underlying analysis snapshot, so the content remains grounded even without model access.

## Technical Principles

### Deterministic math before generation

The model never decides whether a price is stale, whether an edge exists, or whether an arbitrage is real. Those decisions are computed in code.

### Tool use over raw context stuffing

The model works through explicit tools instead of receiving the full dataset as free-form prompt context. This keeps responses inspectable and reduces unsupported claims.

### Grounded fallbacks

The system remains usable without an API key. If the model is unavailable, the app still generates a local briefing and local follow-up answers from the deterministic analysis state.

### Small deployment surface

The entire project runs in Python with Flask, which keeps local setup and deployment simple.

## Project Structure

- `app/main.py`: Flask app and HTTP routes
- `app/analysis.py`: deterministic odds analysis
- `app/odds_math.py`: pricing formulas
- `app/tools.py`: tool schemas and handlers
- `app/agent.py`: briefing and chat orchestration
- `app/reporting.py`: deterministic briefing and chat fallback
- `app/llm.py`: OpenAI tool-calling client wrapper
- `app/evals.py`: deterministic eval harness
- `tests/`: unit tests and integration-style checks
- `sample_odds_data - Betstamp AI Odds Agent.json`: sample market data

## Stack

- Python 3.12
- Flask
- OpenAI Chat Completions tool calling
- Pipenv
- Plain HTML, CSS, and JavaScript frontend

## Setup

1. Install dependencies:

```bash
PIPENV_VENV_IN_PROJECT=1 pipenv install --dev
```

2. Copy the environment template:

```bash
cp .env.example .env
```

3. Set any optional environment variables:

- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `FLASK_SECRET_KEY`
- `BASIC_AUTH_USERNAME`
- `BASIC_AUTH_PASSWORD`
- `ODDS_DATA_FILE`
- `STALE_MINUTES_THRESHOLD`
- `VALUE_EDGE_THRESHOLD`

4. Start the app:

```bash
PIPENV_VENV_IN_PROJECT=1 pipenv run flask --app app.main run --debug
```

5. Open [http://127.0.0.1:5000](http://127.0.0.1:5000)

## Running Tests

```bash
PIPENV_VENV_IN_PROJECT=1 pipenv run pytest
```

To run the deterministic eval harness directly:

```bash
PIPENV_VENV_IN_PROJECT=1 pipenv run python - <<'PY'
from app.evals import run_agent_eval, build_deterministic_agent_service
print(run_agent_eval(build_deterministic_agent_service()).to_markdown())
PY
```

## LLM Mode vs Local Mode

### When `OPENAI_API_KEY` is configured

- The briefing is generated through tool use.
- Follow-up chat answers are generated through tool use.
- The UI shows the tool trace for the latest response.

### When `OPENAI_API_KEY` is not configured, or the API is unavailable

- The deterministic analysis engine still runs.
- The system renders a local markdown briefing.
- Follow-up chat falls back to rule-based grounded answers.

This keeps the project testable and usable even without external connectivity.

## Authentication

The app supports HTTP Basic authentication for the UI and API routes.

Set these environment variables:

- `BASIC_AUTH_USERNAME`
- `BASIC_AUTH_PASSWORD`

When both values are present:

- `GET /`
- `POST /api/briefing`
- `POST /api/chat`
- `POST /api/chat/stream`

all require authentication.

`GET /api/health` remains open for deployment health checks.

In practice this means:

- a browser or API client must send valid credentials before it can open the app or call the protected endpoints
- the health endpoint stays unauthenticated so deployment platforms can still probe service health
- if you do not set `BASIC_AUTH_USERNAME` and `BASIC_AUTH_PASSWORD`, auth is effectively disabled

## Example Questions

After generating a briefing, you can ask questions such as:

- Why was the Denver game flagged?
- Which books look least reliable tonight?
- Is there arbitrage on this slate?
- What is the best line for Bucks vs Nuggets?
- Show me how far Caesars is from consensus on the Utah total.

## Known Limitations

- Value detection is currently focused on moneyline pricing.
- Arbitrage detection is currently limited to two-way moneylines.
- Session state is stored in memory.
- The deterministic fallback chat is intentionally narrower than the full tool-using LLM path.
- HTTP Basic auth is intentionally simple; it is useful as a deployment gate, not a full user-management system.

## Deployment

The included `Procfile` runs:

```bash
gunicorn app.main:app
```

The included `railway.json` can be used for Railway-style deployment.

For a minimal deployment, make sure the environment includes:

- `OPENAI_API_KEY` if you want live LLM mode
- `OPENAI_MODEL` if you want to override the default model
- `FLASK_SECRET_KEY`

## Why This Project Exists

This project is a practical example of how to combine deterministic market analysis with an AI agent interface.

The core idea is simple:

- use code for the math
- use tools for grounding
- use the model for explanation and interaction

That separation makes the system easier to test, easier to debug, and safer to trust than a prompt-only approach.
