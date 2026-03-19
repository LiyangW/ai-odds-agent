from __future__ import annotations

from datetime import UTC, datetime
from statistics import median

import pytest

from app.analysis import OddsAnalysisService
from app.config import settings
from app.odds_math import no_vig_probabilities, probability_to_american
from app.repository import OddsRepository
from app.tools import ToolRegistry


def build_registry() -> ToolRegistry:
    repository = OddsRepository(settings.data_file)
    analysis_service = OddsAnalysisService(repository)
    return ToolRegistry(repository, analysis_service)


def test_registry_exposes_narrow_tool_schemas():
    registry = build_registry()
    names = [schema["function"]["name"] for schema in registry.schemas]

    assert "explain_anomaly" in names
    assert "compare_game_consensus" in names
    assert "get_best_lines_for_game" in names
    assert "inspect_arbitrage" in names
    assert "get_game_analysis" in names


def test_compare_game_consensus_returns_no_vig_fair_market_view():
    registry = build_registry()
    payload = registry.execute(
        "compare_game_consensus",
        {"game_id": "nba_20260320_den_mil", "market": "moneyline"},
    )

    assert set(payload) == {"game", "market", "consensus", "books"}
    assert payload["market"] == "moneyline"
    assert payload["game"]["game_id"] == "nba_20260320_den_mil"
    assert payload["consensus"]["Milwaukee Bucks"] == {
        "fair_probability_pct": 54.04,
        "fair_odds": -118,
    }
    assert payload["consensus"]["Denver Nuggets"] == {
        "fair_probability_pct": 45.96,
        "fair_odds": 118,
    }
    assert len(payload["books"]) == 8
    assert all(
        set(book) == {"sportsbook", "home_odds", "away_odds", "home_delta_pct", "away_delta_pct"}
        for book in payload["books"]
    )


def test_compare_game_consensus_matches_game_analysis_for_all_games():
    registry = build_registry()

    for game in registry.repository.list_games():
        game_id = game["game_id"]
        analysis = registry.analysis_service.get_game_analysis(game_id)
        payload = registry.execute(
            "compare_game_consensus",
            {"game_id": game_id, "market": "moneyline"},
        )

        home_team = analysis["home_team"]
        away_team = analysis["away_team"]
        assert payload["consensus"][home_team]["fair_probability_pct"] == analysis["consensus_moneyline"][
            home_team
        ]["fair_probability_pct"]
        assert payload["consensus"][home_team]["fair_odds"] == analysis["consensus_moneyline"][home_team][
            "fair_odds"
        ]
        assert payload["consensus"][away_team]["fair_probability_pct"] == analysis["consensus_moneyline"][
            away_team
        ]["fair_probability_pct"]
        assert payload["consensus"][away_team]["fair_odds"] == analysis["consensus_moneyline"][away_team][
            "fair_odds"
        ]


def test_tools_accept_human_readable_matchup_queries():
    registry = build_registry()

    payload = registry.execute(
        "get_game_analysis",
        {"game_id": "Denver Nuggets @ Milwaukee Bucks"},
    )

    assert payload["game_id"] == "nba_20260320_den_mil"
    assert payload["matchup"] == "Denver Nuggets @ Milwaukee Bucks"


def test_book_deltas_are_based_on_no_vig_probabilities():
    registry = build_registry()
    rows = registry.repository.get_game_rows("nba_20260320_den_mil")
    payload = registry.execute(
        "compare_game_consensus",
        {"game_id": "nba_20260320_den_mil", "market": "moneyline"},
    )
    betmgm = next(book for book in payload["books"] if book["sportsbook"] == "BetMGM")
    betmgm_row = next(row for row in rows if row["sportsbook"] == "BetMGM")

    consensus_home_probability = payload["consensus"]["Milwaukee Bucks"]["fair_probability_pct"] / 100
    consensus_away_probability = payload["consensus"]["Denver Nuggets"]["fair_probability_pct"] / 100
    betmgm_home_probability, betmgm_away_probability = no_vig_probabilities(
        betmgm_row["markets"]["moneyline"]["home_odds"],
        betmgm_row["markets"]["moneyline"]["away_odds"],
    )

    assert betmgm["home_delta_pct"] == round(
        (betmgm_home_probability - consensus_home_probability) * 100,
        2,
    )
    assert betmgm["away_delta_pct"] == round(
        (betmgm_away_probability - consensus_away_probability) * 100,
        2,
    )


@pytest.mark.parametrize("market", ["spread", "total"])
def test_non_moneyline_consensus_tools_return_no_vig_probabilities(market: str):
    registry = build_registry()

    for game in registry.repository.list_games():
        payload = registry.execute(
            "compare_game_consensus",
            {"game_id": game["game_id"], "market": market},
        )

        if market == "spread":
            consensus = payload["consensus"]
            home_team = payload["game"]["home_team"]
            away_team = payload["game"]["away_team"]
            home_probability = consensus[home_team]["fair_probability_pct"] / 100
            away_probability = consensus[away_team]["fair_probability_pct"] / 100
            assert home_probability + away_probability == pytest.approx(1.0, abs=1e-12)
            assert consensus[home_team]["fair_odds"] == probability_to_american(home_probability)
            assert consensus[away_team]["fair_odds"] == probability_to_american(away_probability)
        else:
            consensus = payload["consensus"]
            over_probability = consensus["over"]["fair_probability_pct"] / 100
            under_probability = consensus["under"]["fair_probability_pct"] / 100
            assert over_probability + under_probability == pytest.approx(1.0, abs=1e-12)
            assert consensus["over"]["fair_odds"] == probability_to_american(over_probability)
            assert consensus["under"]["fair_odds"] == probability_to_american(under_probability)


def test_best_lines_for_game_is_market_specific_and_small():
    registry = build_registry()
    payload = registry.execute(
        "get_best_lines_for_game",
        {"game_id": "nba_20260320_den_mil", "market": "moneyline"},
    )

    assert set(payload) == {"game", "market", "best"}
    assert payload["market"] == "moneyline"
    assert set(payload["best"]) == {"Milwaukee Bucks", "Denver Nuggets"}
    assert payload["best"]["Milwaukee Bucks"] == {"sportsbook": "PointsBet", "odds": -121}
    assert payload["best"]["Denver Nuggets"] == {"sportsbook": "BetMGM", "odds": 165}


def test_explain_anomaly_returns_supporting_context():
    registry = build_registry()
    payload = registry.execute(
        "explain_anomaly",
        {
            "game_id": "nba_20260320_den_mil",
            "sportsbook": "BetMGM",
            "anomaly_type": "outlier_price",
        },
    )

    assert payload["found"] is True
    assert payload["anomaly"]["type"] == "outlier_price"
    assert payload["anomaly"]["sportsbook"] == "BetMGM"
    assert set(payload) == {"found", "game", "anomaly", "support"}
    assert set(payload["support"]) == {"consensus", "book"}


def test_explain_stale_anomaly_returns_true_median_timestamp():
    registry = build_registry()
    payload = registry.execute(
        "explain_anomaly",
        {
            "game_id": "nba_20260320_atl_cha",
            "sportsbook": "Caesars",
            "anomaly_type": "stale_line",
        },
    )
    rows = registry.repository.get_game_rows("nba_20260320_atl_cha")
    median_timestamp = median(
        [
            datetime.fromisoformat(row["last_updated"].replace("Z", "+00:00")).timestamp()
            for row in rows
        ]
    )
    expected_median = datetime.fromtimestamp(median_timestamp, tz=UTC).isoformat(timespec="seconds").replace(
        "+00:00",
        "Z",
    )

    assert payload["found"] is True
    assert payload["support"]["median_last_updated"] == expected_median
    assert payload["support"]["threshold_minutes"] == registry.analysis_service.stale_minutes_threshold


def test_inspect_arbitrage_returns_single_game_summary():
    registry = build_registry()
    payload = registry.execute("inspect_arbitrage", {"game_id": "nba_20260320_den_mil"})

    assert payload["game"]["game_id"] == "nba_20260320_den_mil"
    assert payload["exists"] is True
    assert set(payload) >= {"game", "exists", "best_pair", "combined_implied_probability_pct", "profit_margin_pct"}
    assert payload["best_pair"] == {
        "home": {"sportsbook": "PointsBet", "odds": -121},
        "away": {"sportsbook": "BetMGM", "odds": 165},
    }
    assert payload["combined_implied_probability_pct"] == 92.49
    assert payload["profit_margin_pct"] == 7.51


def test_existing_handlers_still_work():
    registry = build_registry()

    games = registry.execute("list_games", {})
    overview = registry.execute("get_market_overview", {})
    game_analysis = registry.execute("get_game_analysis", {"game_id": "nba_20260320_den_mil"})

    assert len(games["games"]) == 10
    assert "overview" in overview
    assert game_analysis["game_id"] == "nba_20260320_den_mil"
