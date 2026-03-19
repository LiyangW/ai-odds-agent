from __future__ import annotations

import json
from functools import cached_property
from pathlib import Path
from typing import Any


class OddsRepository:
    def __init__(self, data_file: Path):
        self.data_file = data_file

    @cached_property
    def payload(self) -> dict[str, Any]:
        return json.loads(self.data_file.read_text())

    @property
    def description(self) -> str:
        return str(self.payload.get("description", ""))

    @property
    def notes(self) -> list[str]:
        return list(self.payload.get("notes", []))

    @property
    def generated(self) -> str | None:
        value = self.payload.get("generated")
        return str(value) if value else None

    @cached_property
    def odds_rows(self) -> list[dict[str, Any]]:
        return list(self.payload["odds"])

    @cached_property
    def rows_by_game(self) -> dict[str, list[dict[str, Any]]]:
        rows: dict[str, list[dict[str, Any]]] = {}
        for row in self.odds_rows:
            rows.setdefault(row["game_id"], []).append(row)
        return rows

    def list_games(self) -> list[dict[str, Any]]:
        games: list[dict[str, Any]] = []
        for game_id, rows in self.rows_by_game.items():
            sample = rows[0]
            games.append(
                {
                    "game_id": game_id,
                    "sport": sample["sport"],
                    "home_team": sample["home_team"],
                    "away_team": sample["away_team"],
                    "commence_time": sample["commence_time"],
                    "sportsbook_count": len(rows),
                }
            )
        return sorted(games, key=lambda game: game["commence_time"])

    def get_game_rows(self, game_id: str) -> list[dict[str, Any]]:
        return list(self.rows_by_game.get(game_id, []))
