from __future__ import annotations

import json
from statistics import median
from typing import Any

from .analysis import OddsAnalysisService, iso_z, market_no_vig_consensus_probabilities, median_last_updated
from .odds_math import american_to_implied_probability, no_vig_probabilities, probability_to_american
from .repository import OddsRepository


def _normalize_lookup_text(value: str) -> str:
    return "".join(character if character.isalnum() or character.isspace() else " " for character in value.lower())


def _game_lookup_tokens(row: dict[str, Any]) -> set[str]:
    matchup = _normalize_lookup_text(f'{row["away_team"]} @ {row["home_team"]}').strip()
    tokens: set[str] = {matchup}
    for team_name in (row["home_team"], row["away_team"]):
        normalized = _normalize_lookup_text(team_name).strip()
        parts = [part for part in normalized.split() if part]
        if not normalized:
            continue
        tokens.add(normalized)
        if parts:
            tokens.add(parts[-1])
        if len(parts) >= 2:
            tokens.add(" ".join(parts[-2:]))
    return {token for token in tokens if token}


class ToolRegistry:
    def __init__(self, repository: OddsRepository, analysis_service: OddsAnalysisService):
        self.repository = repository
        self.analysis_service = analysis_service
        self._handlers = {
            "list_games": self.list_games,
            "get_market_overview": self.get_market_overview,
            "list_flagged_anomalies": self.list_flagged_anomalies,
            "list_value_opportunities": self.list_value_opportunities,
            "list_sportsbook_rankings": self.list_sportsbook_rankings,
            "get_game_analysis": self.get_game_analysis,
            "explain_anomaly": self.explain_anomaly,
            "compare_game_consensus": self.compare_game_consensus,
            "get_best_lines_for_game": self.get_best_lines_for_game,
            "inspect_arbitrage": self.inspect_arbitrage,
        }

    @property
    def schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_games",
                    "description": "List the games in the current slate.",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_market_overview",
                    "description": "Get a summary of the overall market, including counts and global trends.",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_flagged_anomalies",
                    "description": "Return stale-line and outlier-price anomalies from the current slate.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "limit": {
                                "type": "integer",
                                "description": "Maximum anomalies to return.",
                                "minimum": 1,
                                "maximum": 25,
                            }
                        },
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_value_opportunities",
                    "description": "Return top moneyline value opportunities based on consensus no-vig fair prices.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "limit": {
                                "type": "integer",
                                "description": "Maximum opportunities to return.",
                                "minimum": 1,
                                "maximum": 25,
                            }
                        },
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_sportsbook_rankings",
                    "description": "Rank sportsbooks by vig quality and reliability.",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_game_analysis",
                    "description": "Inspect one game in detail, including consensus, best lines, vig, and related flags.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "game_id": {
                                "type": "string",
                                "description": "Exact game identifier from list_games, or a human-readable matchup like 'Denver Nuggets @ Milwaukee Bucks'.",
                            }
                        },
                        "required": ["game_id"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "explain_anomaly",
                    "description": "Explain one specific anomaly for a game and sportsbook with supporting context.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "game_id": {
                                "type": "string",
                                "description": "Exact game identifier from list_games, or a human-readable matchup like 'Denver Nuggets @ Milwaukee Bucks'.",
                            },
                            "sportsbook": {
                                "type": "string",
                                "description": "Sportsbook name to inspect.",
                            },
                            "anomaly_type": {
                                "type": "string",
                                "enum": ["stale_line", "outlier_price", "outlier_line"],
                            },
                        },
                        "required": ["game_id", "sportsbook", "anomaly_type"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "compare_game_consensus",
                    "description": "Compare one game's market consensus against each sportsbook for a chosen market.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "game_id": {
                                "type": "string",
                                "description": "Exact game identifier from list_games, or a human-readable matchup like 'Denver Nuggets @ Milwaukee Bucks'.",
                            },
                            "market": {
                                "type": "string",
                                "enum": ["moneyline", "spread", "total"],
                            },
                        },
                        "required": ["game_id", "market"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_best_lines_for_game",
                    "description": "Return the best book and price for one game and market, keeping output compact.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "game_id": {
                                "type": "string",
                                "description": "Exact game identifier from list_games, or a human-readable matchup like 'Denver Nuggets @ Milwaukee Bucks'.",
                            },
                            "market": {
                                "type": "string",
                                "enum": ["moneyline", "spread", "total"],
                            },
                        },
                        "required": ["game_id", "market"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_arbitrage",
                    "description": "Inspect arbitrage status for a single game with a compact result.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "game_id": {
                                "type": "string",
                                "description": "Exact game identifier from list_games, or a human-readable matchup like 'Denver Nuggets @ Milwaukee Bucks'.",
                            }
                        },
                        "required": ["game_id"],
                        "additionalProperties": False,
                    },
                },
            },
        ]

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in self._handlers:
            raise KeyError(f"Unknown tool: {name}")
        return self._handlers[name](**arguments)

    def list_games(self) -> dict[str, Any]:
        return {"games": self.repository.list_games()}

    def get_market_overview(self) -> dict[str, Any]:
        analysis = self.analysis_service.build_daily_analysis()
        return {
            "overview": analysis["overview"],
            "notes": analysis["notes"],
            "arbitrage_opportunities": analysis["arbitrage_opportunities"][:5],
        }

    def list_flagged_anomalies(self, limit: int = 10) -> dict[str, Any]:
        return {"anomalies": self.analysis_service.all_flags[:limit]}

    def list_value_opportunities(self, limit: int = 10) -> dict[str, Any]:
        return {"value_opportunities": self.analysis_service.value_opportunities[:limit]}

    def list_sportsbook_rankings(self) -> dict[str, Any]:
        return {"sportsbook_rankings": self.analysis_service.sportsbook_rankings}

    def get_game_analysis(self, game_id: str) -> dict[str, Any]:
        rows = self._get_game_rows(game_id)
        return self.analysis_service.get_game_analysis(rows[0]["game_id"])

    def _get_game_rows(self, game_id: str) -> list[dict[str, Any]]:
        rows = self.repository.get_game_rows(game_id)
        if not rows:
            normalized_query = _normalize_lookup_text(game_id).strip()
            if normalized_query:
                matches = [
                    candidate_rows
                    for candidate_rows in self.repository.rows_by_game.values()
                    if normalized_query in _game_lookup_tokens(candidate_rows[0])
                ]
                if len(matches) == 1:
                    return list(matches[0])
            raise KeyError(f"Unknown game_id: {game_id}")
        return rows

    def _game_meta(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        sample = rows[0]
        return {
            "game_id": sample["game_id"],
            "sport": sample["sport"],
            "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
            "home_team": sample["home_team"],
            "away_team": sample["away_team"],
            "commence_time": sample["commence_time"],
            "sportsbook_count": len(rows),
        }

    def _moneyline_consensus(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        sample = rows[0]
        home_consensus, away_consensus = market_no_vig_consensus_probabilities(
            rows,
            "moneyline",
            "home_odds",
            "away_odds",
        )
        return {
            "market": "moneyline",
            "consensus": {
                sample["home_team"]: {
                    "fair_probability_pct": round(home_consensus * 100, 2),
                    "fair_odds": probability_to_american(home_consensus),
                },
                sample["away_team"]: {
                    "fair_probability_pct": round(away_consensus * 100, 2),
                    "fair_odds": probability_to_american(away_consensus),
                },
            },
            "books": [
                {
                    "sportsbook": row["sportsbook"],
                    "home_odds": row["markets"]["moneyline"]["home_odds"],
                    "away_odds": row["markets"]["moneyline"]["away_odds"],
                    "home_delta_pct": round(
                        (
                            no_vig_probabilities(
                                row["markets"]["moneyline"]["home_odds"],
                                row["markets"]["moneyline"]["away_odds"],
                            )[0]
                            - home_consensus
                        )
                        * 100,
                        2,
                    ),
                    "away_delta_pct": round(
                        (
                            no_vig_probabilities(
                                row["markets"]["moneyline"]["home_odds"],
                                row["markets"]["moneyline"]["away_odds"],
                            )[1]
                            - away_consensus
                        )
                        * 100,
                        2,
                    ),
                }
                for row in rows
            ],
        }

    def _spread_consensus(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        sample = rows[0]
        home_lines = [row["markets"]["spread"]["home_line"] for row in rows]
        away_lines = [row["markets"]["spread"]["away_line"] for row in rows]
        home_line = median(home_lines)
        away_line = median(away_lines)
        home_prob, away_prob = market_no_vig_consensus_probabilities(
            rows,
            "spread",
            "home_odds",
            "away_odds",
        )
        return {
            "market": "spread",
            "consensus": {
                sample["home_team"]: {
                    "line": home_line,
                    "fair_probability_pct": round(home_prob * 100, 2),
                    "fair_odds": probability_to_american(home_prob),
                },
                sample["away_team"]: {
                    "line": away_line,
                    "fair_probability_pct": round(away_prob * 100, 2),
                    "fair_odds": probability_to_american(away_prob),
                },
            },
            "books": [
                {
                    "sportsbook": row["sportsbook"],
                    "home_line": row["markets"]["spread"]["home_line"],
                    "home_odds": row["markets"]["spread"]["home_odds"],
                    "away_line": row["markets"]["spread"]["away_line"],
                    "away_odds": row["markets"]["spread"]["away_odds"],
                    "home_line_delta": round(row["markets"]["spread"]["home_line"] - home_line, 2),
                    "away_line_delta": round(row["markets"]["spread"]["away_line"] - away_line, 2),
                    "home_delta_pct": round(
                        (
                            no_vig_probabilities(
                                row["markets"]["spread"]["home_odds"],
                                row["markets"]["spread"]["away_odds"],
                            )[0]
                            - home_prob
                        )
                        * 100,
                        2,
                    ),
                    "away_delta_pct": round(
                        (
                            no_vig_probabilities(
                                row["markets"]["spread"]["home_odds"],
                                row["markets"]["spread"]["away_odds"],
                            )[1]
                            - away_prob
                        )
                        * 100,
                        2,
                    ),
                }
                for row in rows
            ],
        }

    def _total_consensus(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        line_values = [row["markets"]["total"]["line"] for row in rows]
        line = median(line_values)
        over_prob, under_prob = market_no_vig_consensus_probabilities(
            rows,
            "total",
            "over_odds",
            "under_odds",
        )
        return {
            "market": "total",
            "consensus": {
                "line": line,
                "over": {
                    "fair_probability_pct": round(over_prob * 100, 2),
                    "fair_odds": probability_to_american(over_prob),
                },
                "under": {
                    "fair_probability_pct": round(under_prob * 100, 2),
                    "fair_odds": probability_to_american(under_prob),
                },
            },
            "books": [
                {
                    "sportsbook": row["sportsbook"],
                    "line": row["markets"]["total"]["line"],
                    "over_odds": row["markets"]["total"]["over_odds"],
                    "under_odds": row["markets"]["total"]["under_odds"],
                    "line_delta": round(row["markets"]["total"]["line"] - line, 2),
                    "over_delta_pct": round(
                        (
                            no_vig_probabilities(
                                row["markets"]["total"]["over_odds"],
                                row["markets"]["total"]["under_odds"],
                            )[0]
                            - over_prob
                        )
                        * 100,
                        2,
                    ),
                    "under_delta_pct": round(
                        (
                            no_vig_probabilities(
                                row["markets"]["total"]["over_odds"],
                                row["markets"]["total"]["under_odds"],
                            )[1]
                            - under_prob
                        )
                        * 100,
                        2,
                    ),
                }
                for row in rows
            ],
        }

    def _consensus_for_market(self, rows: list[dict[str, Any]], market: str) -> dict[str, Any]:
        if market == "moneyline":
            return self._moneyline_consensus(rows)
        if market == "spread":
            return self._spread_consensus(rows)
        if market == "total":
            return self._total_consensus(rows)
        raise ValueError(f"Unknown market: {market}")

    def _best_lines_for_market(self, rows: list[dict[str, Any]], market: str) -> dict[str, Any]:
        sample = rows[0]
        if market == "moneyline":
            best_home = min(
                rows,
                key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["home_odds"]),
            )
            best_away = min(
                rows,
                key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["away_odds"]),
            )
            return {
                "market": "moneyline",
                "best": {
                    sample["home_team"]: {
                        "sportsbook": best_home["sportsbook"],
                        "odds": best_home["markets"]["moneyline"]["home_odds"],
                    },
                    sample["away_team"]: {
                        "sportsbook": best_away["sportsbook"],
                        "odds": best_away["markets"]["moneyline"]["away_odds"],
                    },
                },
            }
        if market == "spread":
            best_home = self.analysis_service._best_spread_side(rows, "home")
            best_away = self.analysis_service._best_spread_side(rows, "away")
            return {
                "market": "spread",
                "best": {
                    sample["home_team"]: {
                        "sportsbook": best_home["sportsbook"],
                        "line": best_home["markets"]["spread"]["home_line"],
                        "odds": best_home["markets"]["spread"]["home_odds"],
                    },
                    sample["away_team"]: {
                        "sportsbook": best_away["sportsbook"],
                        "line": best_away["markets"]["spread"]["away_line"],
                        "odds": best_away["markets"]["spread"]["away_odds"],
                    },
                },
            }
        if market == "total":
            best_over = self.analysis_service._best_total_side(rows, "over")
            best_under = self.analysis_service._best_total_side(rows, "under")
            return {
                "market": "total",
                "best": {
                    "over": {
                        "sportsbook": best_over["sportsbook"],
                        "line": best_over["markets"]["total"]["line"],
                        "odds": best_over["markets"]["total"]["over_odds"],
                    },
                    "under": {
                        "sportsbook": best_under["sportsbook"],
                        "line": best_under["markets"]["total"]["line"],
                        "odds": best_under["markets"]["total"]["under_odds"],
                    },
                },
            }
        raise ValueError(f"Unknown market: {market}")

    def explain_anomaly(self, game_id: str, sportsbook: str, anomaly_type: str) -> dict[str, Any]:
        rows = self._get_game_rows(game_id)
        matching_flags = [
            flag
            for flag in self.analysis_service.all_flags
            if flag["game_id"] == game_id
            and flag["sportsbook"] == sportsbook
            and flag["type"] == anomaly_type
        ]
        if not matching_flags:
            return {
                "found": False,
                "game": self._game_meta(rows),
                "anomaly_type": anomaly_type,
                "sportsbook": sportsbook,
            }

        flag = matching_flags[0]
        if anomaly_type == "stale_line":
            median_updated = iso_z(median_last_updated(rows))
            return {
                "found": True,
                "game": self._game_meta(rows),
                "anomaly": flag,
                "support": {
                    "median_last_updated": median_updated,
                    "threshold_minutes": self.analysis_service.stale_minutes_threshold,
                },
            }
        if anomaly_type == "outlier_price":
            consensus = self._moneyline_consensus(rows)
            book = next(row for row in rows if row["sportsbook"] == sportsbook)
            return {
                "found": True,
                "game": self._game_meta(rows),
                "anomaly": flag,
                "support": {
                    "consensus": consensus["consensus"],
                    "book": {
                        "home_odds": book["markets"]["moneyline"]["home_odds"],
                        "away_odds": book["markets"]["moneyline"]["away_odds"],
                    },
                },
            }
        if anomaly_type == "outlier_line":
            consensus = self._total_consensus(rows)
            book = next(row for row in rows if row["sportsbook"] == sportsbook)
            return {
                "found": True,
                "game": self._game_meta(rows),
                "anomaly": flag,
                "support": {
                    "consensus_total_line": consensus["consensus"]["line"],
                    "book_total_line": book["markets"]["total"]["line"],
                },
            }
        raise ValueError(f"Unknown anomaly_type: {anomaly_type}")

    def compare_game_consensus(self, game_id: str, market: str) -> dict[str, Any]:
        rows = self._get_game_rows(game_id)
        return {
            "game": self._game_meta(rows),
            **self._consensus_for_market(rows, market),
        }

    def get_best_lines_for_game(self, game_id: str, market: str) -> dict[str, Any]:
        rows = self._get_game_rows(game_id)
        return {
            "game": self._game_meta(rows),
            **self._best_lines_for_market(rows, market),
        }

    def inspect_arbitrage(self, game_id: str) -> dict[str, Any]:
        rows = self._get_game_rows(game_id)
        opportunity = next(
            (item for item in self.analysis_service.arbitrage_opportunities if item["game_id"] == game_id),
            None,
        )
        best_home = min(
            rows,
            key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["home_odds"]),
        )
        best_away = min(
            rows,
            key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["away_odds"]),
        )
        combined_implied_probability = round(
            american_to_implied_probability(best_home["markets"]["moneyline"]["home_odds"])
            + american_to_implied_probability(best_away["markets"]["moneyline"]["away_odds"]),
            4,
        )
        result = {
            "game": self._game_meta(rows),
            "exists": opportunity is not None,
            "best_pair": {
                "home": {
                    "sportsbook": best_home["sportsbook"],
                    "odds": best_home["markets"]["moneyline"]["home_odds"],
                },
                "away": {
                    "sportsbook": best_away["sportsbook"],
                    "odds": best_away["markets"]["moneyline"]["away_odds"],
                },
            },
            "combined_implied_probability_pct": round(combined_implied_probability * 100, 2),
            "profit_margin_pct": round((1 - combined_implied_probability) * 100, 2),
        }
        if opportunity is not None:
            result["opportunity"] = {
                "home_book": opportunity["home_book"],
                "away_book": opportunity["away_book"],
                "home_odds": opportunity["home_odds"],
                "away_odds": opportunity["away_odds"],
                "profit_margin_pct": opportunity["profit_margin_pct"],
            }
        return result

    @staticmethod
    def preview_payload(payload: dict[str, Any], max_chars: int = 420) -> str:
        rendered = json.dumps(payload, indent=2)
        if len(rendered) <= max_chars:
            return rendered
        return rendered[: max_chars - 3] + "..."
