from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from functools import cached_property
from statistics import median
from typing import Any

from .config import settings
from .odds_math import (
    american_to_implied_probability,
    no_vig_probabilities,
    probability_to_american,
    two_way_vig,
)
from .repository import OddsRepository


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def format_pct(value: float) -> float:
    return round(value * 100, 2)


def iso_z(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def median_datetime(values: list[datetime]) -> datetime:
    if not values:
        raise ValueError("median_datetime requires at least one timestamp.")
    return datetime.fromtimestamp(
        median([value.timestamp() for value in values]),
        tz=UTC,
    )


def median_last_updated(rows: list[dict[str, Any]]) -> datetime:
    return median_datetime([parse_timestamp(row["last_updated"]) for row in rows])


def confidence_from_magnitude(magnitude: float, scale: float, floor: float = 0.5, ceiling: float = 0.99) -> float:
    if scale <= 0:
        return round(ceiling, 2)
    normalized = min(1.0, max(0.0, magnitude / scale))
    return round(floor + (ceiling - floor) * normalized, 2)


def median_vig_pct(rows: list[dict[str, Any]], market_key: str, home_odds_key: str, away_odds_key: str) -> float:
    return round(
        median(
            [
                two_way_vig(
                    row["markets"][market_key][home_odds_key],
                    row["markets"][market_key][away_odds_key],
                )
                * 100
                for row in rows
            ]
        ),
        2,
    )


def explicit_probability_payload(odds: int | float) -> dict[str, Any]:
    probability = american_to_implied_probability(odds)
    return {
        "odds": odds,
        "implied_probability_pct": format_pct(probability),
    }


def market_no_vig_consensus_probabilities(
    rows: list[dict[str, Any]],
    market_key: str,
    first_odds_key: str,
    second_odds_key: str,
) -> tuple[float, float]:
    first_probabilities = [
        no_vig_probabilities(
            row["markets"][market_key][first_odds_key],
            row["markets"][market_key][second_odds_key],
        )[0]
        for row in rows
    ]
    first_consensus = median(first_probabilities)
    return first_consensus, 1 - first_consensus


class OddsAnalysisService:
    def __init__(self, repository: OddsRepository):
        self.repository = repository
        self.stale_minutes_threshold = settings.stale_minutes_threshold
        self.value_edge_threshold = settings.value_edge_threshold

    @cached_property
    def rows_by_game(self) -> dict[str, list[dict[str, Any]]]:
        return self.repository.rows_by_game

    @cached_property
    def stale_flags(self) -> list[dict[str, Any]]:
        flags: list[dict[str, Any]] = []
        for game_id, rows in self.rows_by_game.items():
            median_time = median_last_updated(rows)
            sample = rows[0]
            for row in rows:
                minutes_stale = round(
                    (median_time - parse_timestamp(row["last_updated"])).total_seconds() / 60
                )
                if minutes_stale >= self.stale_minutes_threshold:
                    confidence = confidence_from_magnitude(minutes_stale, self.stale_minutes_threshold * 2)
                    flags.append(
                        {
                            "type": "stale_line",
                            "severity": "high",
                            "game_id": game_id,
                            "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
                            "sportsbook": row["sportsbook"],
                            "last_updated": row["last_updated"],
                            "minutes_stale": minutes_stale,
                            "threshold_minutes": self.stale_minutes_threshold,
                            "confidence": confidence,
                            "math_summary": (
                                f'Median market timestamp {iso_z(median_time)} versus '
                                f'{row["sportsbook"]} timestamp {row["last_updated"]} '
                                f'= {minutes_stale} minute lag against a '
                                f'{self.stale_minutes_threshold} minute threshold.'
                            ),
                            "math": {
                                "median_last_updated": iso_z(median_time),
                                "book_last_updated": row["last_updated"],
                                "delta_minutes": minutes_stale,
                                "threshold_minutes": self.stale_minutes_threshold,
                            },
                            "summary": (
                                f'{row["sportsbook"]} is {minutes_stale} minutes older than the '
                                f'market median for {sample["away_team"]} @ {sample["home_team"]}.'
                            ),
                        }
                    )
        return sorted(flags, key=lambda flag: flag["minutes_stale"], reverse=True)

    @cached_property
    def price_outlier_flags(self) -> list[dict[str, Any]]:
        flags: list[dict[str, Any]] = []
        for game_id, rows in self.rows_by_game.items():
            sample = rows[0]
            consensus_home, consensus_away = market_no_vig_consensus_probabilities(
                rows,
                "moneyline",
                "home_odds",
                "away_odds",
            )
            for row in rows:
                home_odds = row["markets"]["moneyline"]["home_odds"]
                away_odds = row["markets"]["moneyline"]["away_odds"]
                book_home_no_vig_prob, book_away_no_vig_prob = no_vig_probabilities(
                    home_odds,
                    away_odds,
                )
                home_gap = abs(book_home_no_vig_prob - consensus_home)
                away_gap = abs(book_away_no_vig_prob - consensus_away)
                if max(home_gap, away_gap) >= 0.045:
                    outlier_side = "home" if home_gap >= away_gap else "away"
                    confidence = confidence_from_magnitude(max(home_gap, away_gap), 0.045 * 2)
                    flags.append(
                        {
                            "type": "outlier_price",
                            "severity": "medium",
                            "game_id": game_id,
                            "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
                            "sportsbook": row["sportsbook"],
                            "market": "moneyline",
                            "outlier_side": outlier_side,
                            "home_odds": home_odds,
                            "away_odds": away_odds,
                            "home_gap_pct": round(home_gap * 100, 2),
                            "away_gap_pct": round(away_gap * 100, 2),
                            "confidence": confidence,
                            "math_summary": (
                                f'Consensus no-vig home {format_pct(consensus_home)}% vs book no-vig '
                                f'{format_pct(book_home_no_vig_prob)}% '
                                f'(gap {round(home_gap * 100, 2)} pts); '
                                f'consensus no-vig away {format_pct(consensus_away)}% vs book no-vig '
                                f'{format_pct(book_away_no_vig_prob)}% '
                                f'(gap {round(away_gap * 100, 2)} pts).'
                            ),
                            "math": {
                                "consensus_no_vig_home_probability_pct": format_pct(consensus_home),
                                "book_no_vig_home_probability_pct": format_pct(book_home_no_vig_prob),
                                "home_gap_pct": round(home_gap * 100, 2),
                                "consensus_no_vig_away_probability_pct": format_pct(consensus_away),
                                "book_no_vig_away_probability_pct": format_pct(book_away_no_vig_prob),
                                "away_gap_pct": round(away_gap * 100, 2),
                            },
                            "summary": (
                                f'{row["sportsbook"]} is materially off consensus on the moneyline for '
                                f'{sample["away_team"]} @ {sample["home_team"]}.'
                            ),
                        }
                    )
            total_lines = [row["markets"]["total"]["line"] for row in rows]
            consensus_total = median(total_lines)
            for row in rows:
                total_line = row["markets"]["total"]["line"]
                total_gap = abs(total_line - consensus_total)
                if total_gap >= 4:
                    confidence = confidence_from_magnitude(total_gap, 4 * 2)
                    flags.append(
                        {
                            "type": "outlier_line",
                            "severity": "medium",
                            "game_id": game_id,
                            "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
                            "sportsbook": row["sportsbook"],
                            "market": "total",
                            "line": total_line,
                            "consensus_line": consensus_total,
                            "line_gap": round(total_gap, 2),
                            "confidence": confidence,
                            "math_summary": (
                                f'Consensus total {consensus_total} versus {row["sportsbook"]} line '
                                f'{total_line} = {round(total_line - consensus_total, 2)} point delta.'
                            ),
                            "math": {
                                "consensus_total_line": consensus_total,
                                "book_total_line": total_line,
                                "line_gap": round(total_gap, 2),
                                "line_delta": round(total_line - consensus_total, 2),
                            },
                            "summary": (
                                f'{row["sportsbook"]} total line {total_line} is far from the '
                                f'{consensus_total} consensus for {sample["away_team"]} @ {sample["home_team"]}.'
                            ),
                        }
                    )
        return flags

    @cached_property
    def arbitrage_opportunities(self) -> list[dict[str, Any]]:
        opportunities: list[dict[str, Any]] = []
        for game_id, rows in self.rows_by_game.items():
            sample = rows[0]
            best_home = min(
                rows,
                key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["home_odds"]),
            )
            best_away = min(
                rows,
                key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["away_odds"]),
            )
            best_home_odds = best_home["markets"]["moneyline"]["home_odds"]
            best_away_odds = best_away["markets"]["moneyline"]["away_odds"]
            home_prob = american_to_implied_probability(best_home_odds)
            away_prob = american_to_implied_probability(best_away_odds)
            combined_prob = home_prob + away_prob
            if combined_prob < 1:
                profit_margin_pct = round((1 - combined_prob) * 100, 2)
                confidence = confidence_from_magnitude(profit_margin_pct, 5.0)
                opportunities.append(
                    {
                        "game_id": game_id,
                        "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
                        "home_team": sample["home_team"],
                        "away_team": sample["away_team"],
                        "home_book": best_home["sportsbook"],
                        "away_book": best_away["sportsbook"],
                        "home_odds": best_home_odds,
                        "away_odds": best_away_odds,
                        "combined_implied_probability": round(combined_prob, 4),
                        "risk_free_margin_pct": profit_margin_pct,
                        "profit_margin_pct": profit_margin_pct,
                        "confidence": confidence,
                        "math_summary": (
                            f'Best home implied {format_pct(home_prob)}% + best away implied '
                            f'{format_pct(away_prob)}% = {format_pct(combined_prob)}%; '
                            f'risk-free margin {profit_margin_pct}%.'
                        ),
                        "math": {
                            "home_implied_probability_pct": format_pct(home_prob),
                            "away_implied_probability_pct": format_pct(away_prob),
                            "combined_implied_probability_pct": format_pct(combined_prob),
                            "risk_free_margin_pct": profit_margin_pct,
                        },
                        "summary": (
                            f'Arbitrage is available on {sample["away_team"]} @ {sample["home_team"]}: '
                            f'{best_home["sportsbook"]} {sample["home_team"]} {best_home_odds}, '
                            f'{best_away["sportsbook"]} {sample["away_team"]} {best_away_odds}.'
                        ),
                    }
                )
        return sorted(
            opportunities,
            key=lambda opportunity: opportunity["profit_margin_pct"],
            reverse=True,
        )

    @cached_property
    def value_opportunities(self) -> list[dict[str, Any]]:
        opportunities: list[dict[str, Any]] = []
        for game_id, rows in self.rows_by_game.items():
            sample = rows[0]
            fair_home_probs: list[float] = []
            fair_away_probs: list[float] = []
            for row in rows:
                home_prob, away_prob = no_vig_probabilities(
                    row["markets"]["moneyline"]["home_odds"],
                    row["markets"]["moneyline"]["away_odds"],
                )
                fair_home_probs.append(home_prob)
                fair_away_probs.append(away_prob)
            consensus_home = median(fair_home_probs)
            consensus_away = median(fair_away_probs)
            fair_home_odds = probability_to_american(consensus_home)
            fair_away_odds = probability_to_american(consensus_away)
            for row in rows:
                home_odds = row["markets"]["moneyline"]["home_odds"]
                away_odds = row["markets"]["moneyline"]["away_odds"]
                home_prob = american_to_implied_probability(home_odds)
                away_prob = american_to_implied_probability(away_odds)
                home_edge = consensus_home - home_prob
                away_edge = consensus_away - away_prob
                if home_edge >= self.value_edge_threshold:
                    confidence = confidence_from_magnitude(home_edge, self.value_edge_threshold * 2)
                    opportunities.append(
                        {
                            "game_id": game_id,
                            "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
                            "sportsbook": row["sportsbook"],
                            "market": "moneyline",
                            "side": sample["home_team"],
                            "odds": home_odds,
                            "consensus_fair_odds": fair_home_odds,
                            "edge_pct": round(home_edge * 100, 2),
                            "confidence": confidence,
                            "math_summary": (
                                f'Consensus no-vig home {format_pct(consensus_home)}% vs '
                                f'{row["sportsbook"]} {sample["home_team"]} {format_pct(home_prob)}% '
                                f'= {round(home_edge * 100, 2)} point edge.'
                            ),
                            "math": {
                                "consensus_no_vig_probability_pct": format_pct(consensus_home),
                                "book_implied_probability_pct": format_pct(home_prob),
                                "edge_pct": round(home_edge * 100, 2),
                                "fair_odds": fair_home_odds,
                            },
                            "summary": (
                                f'{row["sportsbook"]} offers {sample["home_team"]} {home_odds}, '
                                f'better than the consensus no-vig fair price of {fair_home_odds}.'
                            ),
                        }
                    )
                if away_edge >= self.value_edge_threshold:
                    confidence = confidence_from_magnitude(away_edge, self.value_edge_threshold * 2)
                    opportunities.append(
                        {
                            "game_id": game_id,
                            "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
                            "sportsbook": row["sportsbook"],
                            "market": "moneyline",
                            "side": sample["away_team"],
                            "odds": away_odds,
                            "consensus_fair_odds": fair_away_odds,
                            "edge_pct": round(away_edge * 100, 2),
                            "confidence": confidence,
                            "math_summary": (
                                f'Consensus no-vig away {format_pct(consensus_away)}% vs '
                                f'{row["sportsbook"]} {sample["away_team"]} {format_pct(away_prob)}% '
                                f'= {round(away_edge * 100, 2)} point edge.'
                            ),
                            "math": {
                                "consensus_no_vig_probability_pct": format_pct(consensus_away),
                                "book_implied_probability_pct": format_pct(away_prob),
                                "edge_pct": round(away_edge * 100, 2),
                                "fair_odds": fair_away_odds,
                            },
                            "summary": (
                                f'{row["sportsbook"]} offers {sample["away_team"]} {away_odds}, '
                                f'better than the consensus no-vig fair price of {fair_away_odds}.'
                            ),
                        }
                    )
        return sorted(opportunities, key=lambda opportunity: opportunity["edge_pct"], reverse=True)

    @cached_property
    def sportsbook_rankings(self) -> list[dict[str, Any]]:
        by_book: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "vig_samples": [],
                "stale_flags": 0,
                "outlier_flags": 0,
            }
        )
        for rows in self.rows_by_game.values():
            for row in rows:
                book = by_book[row["sportsbook"]]
                markets = row["markets"]
                book["vig_samples"].append(
                    two_way_vig(markets["moneyline"]["home_odds"], markets["moneyline"]["away_odds"])
                )
                book["vig_samples"].append(
                    two_way_vig(markets["spread"]["home_odds"], markets["spread"]["away_odds"])
                )
                book["vig_samples"].append(
                    two_way_vig(markets["total"]["over_odds"], markets["total"]["under_odds"])
                )
        for flag in self.stale_flags:
            by_book[flag["sportsbook"]]["stale_flags"] += 1
        for flag in self.price_outlier_flags:
            by_book[flag["sportsbook"]]["outlier_flags"] += 1

        rankings: list[dict[str, Any]] = []
        for sportsbook, stats in by_book.items():
            avg_vig = sum(stats["vig_samples"]) / len(stats["vig_samples"])
            score = 100 - (avg_vig * 100 * 3) - (stats["stale_flags"] * 6) - (stats["outlier_flags"] * 8)
            rankings.append(
                {
                    "sportsbook": sportsbook,
                    "average_vig_pct": round(avg_vig * 100, 2),
                    "stale_flags": stats["stale_flags"],
                    "outlier_flags": stats["outlier_flags"],
                    "quality_score": round(score, 2),
                    "confidence": confidence_from_magnitude(score, 100.0),
                    "summary": (
                        f'{sportsbook} averages {round(avg_vig * 100, 2)}% vig with '
                        f'{stats["stale_flags"]} stale flags and {stats["outlier_flags"]} pricing anomalies.'
                    ),
                }
            )
        return sorted(rankings, key=lambda ranking: ranking["quality_score"], reverse=True)

    def _best_spread_side(self, rows: list[dict[str, Any]], side: str) -> dict[str, Any]:
        if side == "home":
            return max(
                rows,
                key=lambda row: (
                    row["markets"]["spread"]["home_line"],
                    -american_to_implied_probability(row["markets"]["spread"]["home_odds"]),
                ),
            )
        return max(
            rows,
            key=lambda row: (
                row["markets"]["spread"]["away_line"],
                -american_to_implied_probability(row["markets"]["spread"]["away_odds"]),
            ),
        )

    def _best_total_side(self, rows: list[dict[str, Any]], side: str) -> dict[str, Any]:
        if side == "over":
            return min(
                rows,
                key=lambda row: (
                    row["markets"]["total"]["line"],
                    american_to_implied_probability(row["markets"]["total"]["over_odds"]),
                ),
            )
        return max(
            rows,
            key=lambda row: (
                row["markets"]["total"]["line"],
                -american_to_implied_probability(row["markets"]["total"]["under_odds"]),
            ),
        )

    def _best_lines_for_game(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        sample = rows[0]
        best_home_ml = min(
            rows,
            key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["home_odds"]),
        )
        best_away_ml = min(
            rows,
            key=lambda row: american_to_implied_probability(row["markets"]["moneyline"]["away_odds"]),
        )
        best_home_spread = self._best_spread_side(rows, "home")
        best_away_spread = self._best_spread_side(rows, "away")
        best_over = self._best_total_side(rows, "over")
        best_under = self._best_total_side(rows, "under")
        moneyline_vig_pct = median_vig_pct(rows, "moneyline", "home_odds", "away_odds")
        spread_vig_pct = median_vig_pct(rows, "spread", "home_odds", "away_odds")
        total_vig_pct = median_vig_pct(rows, "total", "over_odds", "under_odds")
        return {
            "moneyline": {
                sample["home_team"]: {
                    "sportsbook": best_home_ml["sportsbook"],
                    "odds": best_home_ml["markets"]["moneyline"]["home_odds"],
                },
                sample["away_team"]: {
                    "sportsbook": best_away_ml["sportsbook"],
                    "odds": best_away_ml["markets"]["moneyline"]["away_odds"],
                },
            },
            "spread": {
                sample["home_team"]: {
                    "sportsbook": best_home_spread["sportsbook"],
                    "line": best_home_spread["markets"]["spread"]["home_line"],
                    "odds": best_home_spread["markets"]["spread"]["home_odds"],
                },
                sample["away_team"]: {
                    "sportsbook": best_away_spread["sportsbook"],
                    "line": best_away_spread["markets"]["spread"]["away_line"],
                    "odds": best_away_spread["markets"]["spread"]["away_odds"],
                },
            },
            "total": {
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
            "market_math": {
                "moneyline_median_vig_pct": moneyline_vig_pct,
                "spread_median_vig_pct": spread_vig_pct,
                "total_median_vig_pct": total_vig_pct,
            },
        }

    def get_game_analysis(self, game_id: str) -> dict[str, Any]:
        rows = self.repository.get_game_rows(game_id)
        if not rows:
            raise KeyError(f"Unknown game_id: {game_id}")
        sample = rows[0]
        consensus_home_prob, consensus_away_prob = market_no_vig_consensus_probabilities(
            rows,
            "moneyline",
            "home_odds",
            "away_odds",
        )
        median_home_vig_pct = round(
            median(
                [
                    two_way_vig(
                        row["markets"]["moneyline"]["home_odds"],
                        row["markets"]["moneyline"]["away_odds"],
                    )
                    * 100
                    for row in rows
                ]
            ),
            2,
        )
        median_spread_vig_pct = round(
            median(
                [
                    two_way_vig(
                        row["markets"]["spread"]["home_odds"],
                        row["markets"]["spread"]["away_odds"],
                    )
                    * 100
                    for row in rows
                ]
            ),
            2,
        )
        median_total_vig_pct = round(
            median(
                [
                    two_way_vig(
                        row["markets"]["total"]["over_odds"],
                        row["markets"]["total"]["under_odds"],
                    )
                    * 100
                    for row in rows
                ]
            ),
            2,
        )
        related_flags = [
            flag for flag in self.all_flags if flag["game_id"] == game_id
        ]
        return {
            "game_id": game_id,
            "sport": sample["sport"],
            "matchup": f'{sample["away_team"]} @ {sample["home_team"]}',
            "home_team": sample["home_team"],
            "away_team": sample["away_team"],
            "commence_time": sample["commence_time"],
            "consensus_moneyline": {
                sample["home_team"]: {
                    "fair_probability_pct": round(consensus_home_prob * 100, 2),
                    "fair_odds": probability_to_american(consensus_home_prob),
                },
                sample["away_team"]: {
                    "fair_probability_pct": round(consensus_away_prob * 100, 2),
                    "fair_odds": probability_to_american(consensus_away_prob),
                },
            },
            "market_math": {
                "moneyline_median_vig_pct": median_home_vig_pct,
                "spread_median_vig_pct": median_spread_vig_pct,
                "total_median_vig_pct": median_total_vig_pct,
            },
            "best_lines": self._best_lines_for_game(rows),
            "flags": related_flags,
            "sportsbooks": [
                {
                    "sportsbook": row["sportsbook"],
                    "last_updated": row["last_updated"],
                    "moneyline": row["markets"]["moneyline"],
                    "spread": row["markets"]["spread"],
                    "total": row["markets"]["total"],
                    "vig_pct": {
                        "moneyline": round(
                            two_way_vig(
                                row["markets"]["moneyline"]["home_odds"],
                                row["markets"]["moneyline"]["away_odds"],
                            )
                            * 100,
                            2,
                        ),
                        "spread": round(
                            two_way_vig(
                                row["markets"]["spread"]["home_odds"],
                                row["markets"]["spread"]["away_odds"],
                            )
                            * 100,
                            2,
                        ),
                        "total": round(
                            two_way_vig(
                                row["markets"]["total"]["over_odds"],
                                row["markets"]["total"]["under_odds"],
                            )
                            * 100,
                            2,
                        ),
                    },
                }
                for row in sorted(rows, key=lambda item: item["sportsbook"])
            ],
            "game_confidence": confidence_from_magnitude(
                max(
                    median_home_vig_pct,
                    median_spread_vig_pct,
                    median_total_vig_pct,
                ),
                20.0,
            ),
            "arbitrage": [
                opportunity
                for opportunity in self.arbitrage_opportunities
                if opportunity["game_id"] == game_id
            ],
        }

    @cached_property
    def all_flags(self) -> list[dict[str, Any]]:
        return self.stale_flags + self.price_outlier_flags

    def build_daily_analysis(self) -> dict[str, Any]:
        rankings = self.sportsbook_rankings
        games = self.repository.list_games()
        return {
            # The take-home data is UTC-native, so keep the generated timestamp explicit.
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "source_generated_at": self.repository.generated,
            "games": games,
            "notes": self.repository.notes,
            "overview": {
                "game_count": len(games),
                "sportsbook_count": len({row["sportsbook"] for row in self.repository.odds_rows}),
                "flagged_anomaly_count": len(self.all_flags),
                "value_opportunity_count": len(self.value_opportunities),
                "arbitrage_count": len(self.arbitrage_opportunities),
                "sharpest_book": rankings[0]["sportsbook"] if rankings else None,
                "lowest_ranked_book": rankings[-1]["sportsbook"] if rankings else None,
                "highest_confidence_signal": max(
                    (
                        self.all_flags + self.value_opportunities + self.arbitrage_opportunities
                    ),
                    key=lambda item: item.get("confidence", 0),
                    default=None,
                ),
            },
            "flagged_anomalies": self.all_flags,
            "top_value_opportunities": self.value_opportunities[:10],
            "arbitrage_opportunities": self.arbitrage_opportunities,
            "sportsbook_rankings": rankings,
            "game_cards": [self.get_game_analysis(game["game_id"]) for game in games],
        }
