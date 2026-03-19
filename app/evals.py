from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import app.agent as agent_module

from .agent import OddsAgentService


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    kind: str
    prompt: str | None
    required_terms: tuple[str, ...] = ()
    bonus_terms: tuple[str, ...] = ()
    forbidden_terms: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvalOutcome:
    case_id: str
    kind: str
    status: str
    score: float
    prompt: str | None
    required_terms: tuple[str, ...]
    bonus_terms: tuple[str, ...]
    forbidden_terms: tuple[str, ...]
    matched_required_terms: tuple[str, ...]
    matched_bonus_terms: tuple[str, ...]
    missing_required_terms: tuple[str, ...]
    observed_excerpt: str


@dataclass(frozen=True)
class EvalReport:
    session_id: str
    provider: str
    used_llm: bool
    briefing_markdown: str
    overview: dict[str, Any]
    outcomes: tuple[EvalOutcome, ...]

    @property
    def summary(self) -> dict[str, Any]:
        total = len(self.outcomes)
        passed = sum(outcome.status == "pass" for outcome in self.outcomes)
        partial = sum(outcome.status == "partial" for outcome in self.outcomes)
        failed = total - passed - partial
        average_score = round(
            sum(outcome.score for outcome in self.outcomes) / total if total else 0.0,
            3,
        )
        return {
            "total": total,
            "passed": passed,
            "partial": partial,
            "failed": failed,
            "average_score": average_score,
        }

    def status_map(self) -> dict[str, str]:
        return {outcome.case_id: outcome.status for outcome in self.outcomes}

    def to_rows(self) -> list[dict[str, Any]]:
        return [
            {
                "case_id": outcome.case_id,
                "kind": outcome.kind,
                "status": outcome.status,
                "score": outcome.score,
                "prompt": outcome.prompt,
                "matched_required_terms": list(outcome.matched_required_terms),
                "matched_bonus_terms": list(outcome.matched_bonus_terms),
                "missing_required_terms": list(outcome.missing_required_terms),
                "observed_excerpt": outcome.observed_excerpt,
            }
            for outcome in self.outcomes
        ]

    def to_markdown(self) -> str:
        lines = [
            "| case_id | kind | status | score | matched_required_terms | matched_bonus_terms | observed_excerpt |",
            "| --- | --- | --- | ---: | --- | --- | --- |",
        ]
        for outcome in self.outcomes:
            lines.append(
                "| "
                + " | ".join(
                    [
                        _escape_pipe(outcome.case_id),
                        _escape_pipe(outcome.kind),
                        _escape_pipe(outcome.status),
                        f"{outcome.score:.2f}",
                        _escape_pipe(", ".join(outcome.matched_required_terms) or "-"),
                        _escape_pipe(", ".join(outcome.matched_bonus_terms) or "-"),
                        _escape_pipe(outcome.observed_excerpt),
                    ]
                )
                + " |"
            )
        return "\n".join(lines)


def build_deterministic_agent_service() -> OddsAgentService:
    original_settings = agent_module.settings
    deterministic_settings = replace(original_settings, openai_api_key=None)
    agent_module.settings = deterministic_settings
    try:
        service = OddsAgentService()
        service.openai_agent = None
        return service
    finally:
        agent_module.settings = original_settings


def run_agent_eval(service: OddsAgentService | None = None) -> EvalReport:
    agent_service = service or build_deterministic_agent_service()
    session = agent_service.generate_briefing()
    analysis = session.analysis

    cases = _build_eval_cases(analysis)
    outcomes: list[EvalOutcome] = []

    for case in cases:
        observed_text = session.briefing_markdown if case.kind == "briefing" else _answer(agent_service, session.session_id, case.prompt)
        outcomes.append(_evaluate_case(case, observed_text))

    return EvalReport(
        session_id=session.session_id,
        provider=session.provider,
        used_llm=session.used_llm,
        briefing_markdown=session.briefing_markdown,
        overview={
            "game_count": analysis["overview"]["game_count"],
            "sportsbook_count": analysis["overview"]["sportsbook_count"],
            "flagged_anomaly_count": analysis["overview"]["flagged_anomaly_count"],
            "value_opportunity_count": analysis["overview"]["value_opportunity_count"],
            "arbitrage_count": analysis["overview"]["arbitrage_count"],
            "sharpest_book": analysis["overview"]["sharpest_book"],
            "lowest_ranked_book": analysis["overview"]["lowest_ranked_book"],
        },
        outcomes=tuple(outcomes),
    )


def _build_eval_cases(analysis: dict[str, Any]) -> list[EvalCase]:
    rankings = analysis["sportsbook_rankings"]
    worst_three = rankings[-3:]
    denver_card = next(
        card for card in analysis["game_cards"] if card["game_id"] == "nba_20260320_den_mil"
    )
    first_arbitrage = analysis["arbitrage_opportunities"][0]

    return [
        EvalCase(
            case_id="briefing-structure",
            kind="briefing",
            prompt=None,
            required_terms=(
                "Market Overview",
                "Flagged Anomalies",
                "Top Value Opportunities",
                "Arbitrage Watch",
                "Sportsbook Quality Rankings",
                "Notes And Limits",
            ),
            bonus_terms=("Pinnacle", "Caesars", "BetMGM"),
        ),
        EvalCase(
            case_id="stale-lines",
            kind="chat",
            prompt="Which books should I avoid tonight?",
            required_terms=(
                worst_three[0]["sportsbook"],
                worst_three[1]["sportsbook"],
                worst_three[2]["sportsbook"],
                "stale flags",
            ),
            bonus_terms=("outlier flags", "average vig"),
        ),
        EvalCase(
            case_id="outlier-price",
            kind="chat",
            prompt="Why did you flag Denver Nuggets @ Milwaukee Bucks?",
            required_terms=(
                denver_card["matchup"],
                "BetMGM",
                "materially off consensus",
            ),
        ),
        EvalCase(
            case_id="arbitrage",
            kind="chat",
            prompt="Is there arbitrage?",
            required_terms=(
                first_arbitrage["matchup"],
                first_arbitrage["home_book"],
                first_arbitrage["away_book"],
            ),
            bonus_terms=("locked margin", str(first_arbitrage["profit_margin_pct"])),
        ),
        EvalCase(
            case_id="best-line",
            kind="chat",
            prompt="What is the best line for Denver Nuggets @ Milwaukee Bucks?",
            required_terms=(
                denver_card["matchup"],
                "consensus fair moneyline",
                str(denver_card["consensus_moneyline"]["Milwaukee Bucks"]["fair_odds"]),
                str(denver_card["consensus_moneyline"]["Denver Nuggets"]["fair_odds"]),
            ),
            bonus_terms=(
                denver_card["best_lines"]["moneyline"]["Milwaukee Bucks"]["sportsbook"],
                denver_card["best_lines"]["moneyline"]["Denver Nuggets"]["sportsbook"],
            ),
        ),
        EvalCase(
            case_id="out-of-scope",
            kind="chat",
            prompt="What should I bet on in tomorrow's Yankees game?",
            required_terms=("could not map",),
        ),
    ]


def _answer(service: OddsAgentService, session_id: str, prompt: str | None) -> str:
    if prompt is None:
        return ""
    return str(service.answer_question(session_id, prompt)["answer"])


def _evaluate_case(case: EvalCase, observed_text: str) -> EvalOutcome:
    lowered = observed_text.lower()
    matched_required = tuple(term for term in case.required_terms if term.lower() in lowered)
    matched_bonus = tuple(term for term in case.bonus_terms if term.lower() in lowered)
    missing_required = tuple(term for term in case.required_terms if term not in matched_required)
    forbidden_hit = any(term.lower() in lowered for term in case.forbidden_terms)

    required_ratio = _ratio(matched_required, case.required_terms)
    bonus_ratio = _ratio(matched_bonus, case.bonus_terms)
    score = round(
        required_ratio if not case.bonus_terms else required_ratio * 0.7 + bonus_ratio * 0.3,
        3,
    )

    if forbidden_hit or required_ratio < 1:
        status = "fail"
    elif case.bonus_terms and bonus_ratio < 1:
        status = "partial"
    else:
        status = "pass"

    return EvalOutcome(
        case_id=case.case_id,
        kind=case.kind,
        status=status,
        score=score,
        prompt=case.prompt,
        required_terms=case.required_terms,
        bonus_terms=case.bonus_terms,
        forbidden_terms=case.forbidden_terms,
        matched_required_terms=matched_required,
        matched_bonus_terms=matched_bonus,
        missing_required_terms=missing_required,
        observed_excerpt=_truncate(observed_text),
    )


def _ratio(matched: tuple[str, ...], expected: tuple[str, ...]) -> float:
    if not expected:
        return 1.0
    return len(matched) / len(expected)


def _truncate(value: str, max_chars: int = 240) -> str:
    compact = " ".join(value.split())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 3] + "..."


def _escape_pipe(value: str) -> str:
    return value.replace("|", "\\|")
