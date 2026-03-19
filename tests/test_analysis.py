from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime
from statistics import median

import pytest

from app.analysis import (
    OddsAnalysisService,
    confidence_from_magnitude,
    explicit_probability_payload,
    iso_z,
    median_datetime,
    parse_timestamp,
)
from app.config import settings
from app.odds_math import american_to_implied_probability, no_vig_probabilities, probability_to_american, two_way_vig
from app.reporting import render_briefing_markdown, render_follow_up_answer
from app.reporting import find_briefing_grounding_issues, sanitize_llm_briefing_markdown
from app.repository import OddsRepository


def build_analysis_service() -> OddsAnalysisService:
    repository = OddsRepository(settings.data_file)
    return OddsAnalysisService(repository)


def test_flags_seeded_stale_lines():
    service = build_analysis_service()
    stale_flags = service.stale_flags
    sportsbooks = {flag["sportsbook"] for flag in stale_flags}
    assert {"PointsBet", "BetRivers", "Caesars"}.issubset(sportsbooks)
    assert all("confidence" in flag for flag in stale_flags)
    assert all("math_summary" in flag for flag in stale_flags)
    assert all("math" in flag for flag in stale_flags)


def test_analysis_helper_defensive_and_scalar_branches():
    with pytest.raises(ValueError, match="median_datetime requires at least one timestamp"):
        median_datetime([])

    assert confidence_from_magnitude(3.5, 0) == 0.99
    assert explicit_probability_payload(-150) == {
        "odds": -150,
        "implied_probability_pct": round(american_to_implied_probability(-150) * 100, 2),
    }


def test_detects_moneyline_outlier():
    service = build_analysis_service()
    flag = next(
        flag
        for flag in service.price_outlier_flags
        if flag["type"] == "outlier_price"
        and flag["game_id"] == "nba_20260320_den_mil"
        and flag["sportsbook"] == "BetMGM"
    )
    assert flag["confidence"] >= 0.5
    assert flag["math"]["home_gap_pct"] >= 0
    rows = service.rows_by_game["nba_20260320_den_mil"]
    betmgm_row = next(row for row in rows if row["sportsbook"] == "BetMGM")
    consensus_home, consensus_away = (
        median(
            [
                no_vig_probabilities(
                    row["markets"]["moneyline"]["home_odds"],
                    row["markets"]["moneyline"]["away_odds"],
                )[0]
                for row in rows
            ]
        ),
        median(
            [
                no_vig_probabilities(
                    row["markets"]["moneyline"]["home_odds"],
                    row["markets"]["moneyline"]["away_odds"],
                )[1]
                for row in rows
            ]
        ),
    )
    betmgm_home_no_vig, betmgm_away_no_vig = no_vig_probabilities(
        betmgm_row["markets"]["moneyline"]["home_odds"],
        betmgm_row["markets"]["moneyline"]["away_odds"],
    )

    assert flag["math"]["consensus_no_vig_home_probability_pct"] == round(consensus_home * 100, 2)
    assert flag["math"]["book_no_vig_home_probability_pct"] == round(betmgm_home_no_vig * 100, 2)
    assert flag["math"]["home_gap_pct"] == round(abs(betmgm_home_no_vig - consensus_home) * 100, 2)
    assert flag["math"]["consensus_no_vig_away_probability_pct"] == round(consensus_away * 100, 2)
    assert flag["math"]["book_no_vig_away_probability_pct"] == round(betmgm_away_no_vig * 100, 2)
    assert flag["math"]["away_gap_pct"] == round(abs(betmgm_away_no_vig - consensus_away) * 100, 2)
    assert "Consensus no-vig home" in flag["math_summary"]
    assert "book no-vig" in flag["math_summary"]
    assert any(
        candidate["type"] == "outlier_price"
        and candidate["game_id"] == "nba_20260320_den_mil"
        and candidate["sportsbook"] == "BetMGM"
        for candidate in service.price_outlier_flags
    )


def test_detects_arbitrage():
    service = build_analysis_service()
    opportunity = next(
        opportunity
        for opportunity in service.arbitrage_opportunities
        if opportunity["game_id"] == "nba_20260320_den_mil"
    )
    assert opportunity["confidence"] >= 0.5
    assert "math_summary" in opportunity
    assert any(
        candidate["game_id"] == "nba_20260320_den_mil"
        for candidate in service.arbitrage_opportunities
    )


def test_ranks_pinnacle_as_top_tier():
    service = build_analysis_service()
    top_three = {ranking["sportsbook"] for ranking in service.sportsbook_rankings[:3]}
    assert "Pinnacle" in top_three


def test_game_analysis_contains_market_math():
    service = build_analysis_service()
    analysis = service.get_game_analysis("nba_20260320_den_mil")
    assert "market_math" in analysis
    assert analysis["game_confidence"] >= 0.5
    assert analysis["best_lines"]["market_math"]["moneyline_median_vig_pct"] > 0


def test_get_game_analysis_rejects_unknown_game():
    service = build_analysis_service()

    with pytest.raises(KeyError, match="Unknown game_id: nba_missing_game"):
        service.get_game_analysis("nba_missing_game")


def test_stale_flags_use_true_median_timestamp_math():
    service = build_analysis_service()

    for flag in service.stale_flags:
        rows = service.rows_by_game[flag["game_id"]]
        median_timestamp = median([parse_timestamp(row["last_updated"]).timestamp() for row in rows])
        expected_median = datetime.fromtimestamp(median_timestamp, tz=UTC)
        expected_minutes_stale = round(
            (expected_median - parse_timestamp(flag["last_updated"])).total_seconds() / 60
        )

        assert flag["minutes_stale"] == expected_minutes_stale
        assert flag["math"]["delta_minutes"] == expected_minutes_stale
        assert flag["math"]["median_last_updated"] == iso_z(expected_median)


def test_game_analysis_consensus_matches_independent_no_vig_math_for_every_game():
    service = build_analysis_service()

    for game_id, rows in service.rows_by_game.items():
        analysis = service.get_game_analysis(game_id)
        home_team = analysis["home_team"]
        away_team = analysis["away_team"]
        expected_home_probability = median(
            [
                no_vig_probabilities(
                    row["markets"]["moneyline"]["home_odds"],
                    row["markets"]["moneyline"]["away_odds"],
                )[0]
                for row in rows
            ]
        )
        expected_away_probability = 1 - expected_home_probability

        assert analysis["consensus_moneyline"][home_team]["fair_probability_pct"] == round(
            expected_home_probability * 100,
            2,
        )
        assert analysis["consensus_moneyline"][home_team]["fair_odds"] == probability_to_american(
            expected_home_probability
        )
        assert analysis["consensus_moneyline"][away_team]["fair_probability_pct"] == round(
            expected_away_probability * 100,
            2,
        )
        assert analysis["consensus_moneyline"][away_team]["fair_odds"] == probability_to_american(
            expected_away_probability
        )


def test_value_opportunities_match_independent_moneyline_edge_scan():
    service = build_analysis_service()

    expected: list[tuple[str, str, str, int, int, float]] = []
    for game_id, rows in service.rows_by_game.items():
        sample = rows[0]
        fair_home_probability = median(
            [
                no_vig_probabilities(
                    row["markets"]["moneyline"]["home_odds"],
                    row["markets"]["moneyline"]["away_odds"],
                )[0]
                for row in rows
            ]
        )
        fair_away_probability = 1 - fair_home_probability
        fair_home_odds = probability_to_american(fair_home_probability)
        fair_away_odds = probability_to_american(fair_away_probability)

        for row in rows:
            home_odds = row["markets"]["moneyline"]["home_odds"]
            away_odds = row["markets"]["moneyline"]["away_odds"]
            home_edge = fair_home_probability - american_to_implied_probability(home_odds)
            away_edge = fair_away_probability - american_to_implied_probability(away_odds)

            if home_edge >= service.value_edge_threshold:
                expected.append(
                    (
                        game_id,
                        row["sportsbook"],
                        sample["home_team"],
                        home_odds,
                        fair_home_odds,
                        round(home_edge * 100, 2),
                    )
                )
            if away_edge >= service.value_edge_threshold:
                expected.append(
                    (
                        game_id,
                        row["sportsbook"],
                        sample["away_team"],
                        away_odds,
                        fair_away_odds,
                        round(away_edge * 100, 2),
                    )
                )

    observed = [
        (
            opportunity["game_id"],
            opportunity["sportsbook"],
            opportunity["side"],
            opportunity["odds"],
            opportunity["consensus_fair_odds"],
            opportunity["edge_pct"],
        )
        for opportunity in service.value_opportunities
    ]

    assert observed == sorted(expected, key=lambda item: item[-1], reverse=True)


def test_value_opportunities_can_emit_home_side_entries_when_threshold_allows_it():
    service = build_analysis_service()
    service.value_edge_threshold = 0.0

    opportunities = service.value_opportunities

    assert any(
        opportunity["side"] == service.rows_by_game[opportunity["game_id"]][0]["home_team"]
        for opportunity in opportunities
    )


def test_arbitrage_opportunities_match_independent_two_way_scan():
    service = build_analysis_service()

    expected: list[tuple[str, str, int, str, int, float]] = []
    for game_id, rows in service.rows_by_game.items():
        best_home = min(
            rows,
            key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["home_odds"]),
        )
        best_away = min(
            rows,
            key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["away_odds"]),
        )
        combined_probability = (
            american_to_implied_probability(best_home["markets"]["moneyline"]["home_odds"])
            + american_to_implied_probability(best_away["markets"]["moneyline"]["away_odds"])
        )
        if combined_probability < 1:
            expected.append(
                (
                    game_id,
                    best_home["sportsbook"],
                    best_home["markets"]["moneyline"]["home_odds"],
                    best_away["sportsbook"],
                    best_away["markets"]["moneyline"]["away_odds"],
                    round((1 - combined_probability) * 100, 2),
                )
            )

    observed = [
        (
            opportunity["game_id"],
            opportunity["home_book"],
            opportunity["home_odds"],
            opportunity["away_book"],
            opportunity["away_odds"],
            opportunity["profit_margin_pct"],
        )
        for opportunity in service.arbitrage_opportunities
    ]

    assert observed == sorted(expected, key=lambda item: item[-1], reverse=True)


def test_sportsbook_rankings_match_scoring_formula():
    service = build_analysis_service()

    by_book: dict[str, dict[str, float | int | list[float]]] = defaultdict(
        lambda: {
            "vig_samples": [],
            "stale_flags": 0,
            "outlier_flags": 0,
        }
    )
    for rows in service.rows_by_game.values():
        for row in rows:
            stats = by_book[row["sportsbook"]]
            stats["vig_samples"].append(
                two_way_vig(
                    row["markets"]["moneyline"]["home_odds"],
                    row["markets"]["moneyline"]["away_odds"],
                )
            )
            stats["vig_samples"].append(
                two_way_vig(
                    row["markets"]["spread"]["home_odds"],
                    row["markets"]["spread"]["away_odds"],
                )
            )
            stats["vig_samples"].append(
                two_way_vig(
                    row["markets"]["total"]["over_odds"],
                    row["markets"]["total"]["under_odds"],
                )
            )

    for flag in service.stale_flags:
        by_book[flag["sportsbook"]]["stale_flags"] += 1
    for flag in service.price_outlier_flags:
        by_book[flag["sportsbook"]]["outlier_flags"] += 1

    expected = []
    for sportsbook, stats in by_book.items():
        average_vig = sum(stats["vig_samples"]) / len(stats["vig_samples"])
        score = 100 - (average_vig * 100 * 3) - (stats["stale_flags"] * 6) - (stats["outlier_flags"] * 8)
        expected.append(
            (
                sportsbook,
                round(average_vig * 100, 2),
                stats["stale_flags"],
                stats["outlier_flags"],
                round(score, 2),
            )
        )

    observed = [
        (
            ranking["sportsbook"],
            ranking["average_vig_pct"],
            ranking["stale_flags"],
            ranking["outlier_flags"],
            ranking["quality_score"],
        )
        for ranking in service.sportsbook_rankings
    ]

    assert observed == sorted(expected, key=lambda item: item[-1], reverse=True)


def test_briefing_renders_confidence_and_math():
    service = build_analysis_service()
    briefing = render_briefing_markdown(service.build_daily_analysis())
    assert "Confidence:" in briefing
    assert "Math:" in briefing


def test_fallback_follow_up_maps_team_nickname_to_the_correct_game():
    service = build_analysis_service()
    answer = render_follow_up_answer(
        "Why did you flag the Knicks game?",
        service.build_daily_analysis(),
    )

    assert "Golden State Warriors @ New York Knicks" in answer
    assert "was not flagged in the current briefing" in answer


def test_briefing_handles_arbitrage_as_highest_confidence_signal():
    service = build_analysis_service()
    analysis = deepcopy(service.build_daily_analysis())
    analysis["overview"]["highest_confidence_signal"] = analysis["arbitrage_opportunities"][0]

    briefing = render_briefing_markdown(analysis)

    assert "Strongest signal: arbitrage" in briefing
    assert "PointsBet / BetMGM" in briefing


def test_llm_briefing_sanitizer_removes_the_found_issues():
    raw = """
Operational note: Margins under ~1% (MIN @ SAC, LAL @ BOS, POR @ UTA) are sensitive to execution.
Use Pinnacle as the anchor for fair prices.
Interpretation: Caesars is meaningfully higher on the total. could be injury/pace info or just mispricing.
Impact: Prices may move sharply when updated.
Execution risk: The 7.51% arb on DEN @ MIL is robust enough to withstand small moves.
Role: Primary reference for sharp pricing; good anchor for consensus.
Notes: DEN @ MIL offers a robust 7.51% theoretical margin.
Sensitivity: With a 7.51% cushion, this arb is relatively robust to small price moves.
""".strip()

    sanitized = sanitize_llm_briefing_markdown(raw)

    assert "Margins under ~1.5%" in sanitized
    assert "Use market median no-vig consensus as the fair-price anchor." in sanitized
    assert "injury/pace info" not in sanitized
    assert "may change when updated" in sanitized
    assert "largest listed margin, but still verify both legs before betting" in sanitized
    assert "good sharp reference alongside the market consensus" in sanitized
    assert "offers the largest 7.51% theoretical margin on the slate" in sanitized
    assert "largest theoretical cushion on the slate" in sanitized
    assert find_briefing_grounding_issues(sanitized) == []
