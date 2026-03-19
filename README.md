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
