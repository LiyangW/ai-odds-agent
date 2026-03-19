from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ModelOption:
    model_id: str
    rank: int
    label: str
    summary: str

    def to_dict(self) -> dict[str, str | int]:
        return asdict(self)


MODEL_OPTIONS: tuple[ModelOption, ...] = (
    ModelOption(
        model_id="gpt-4o-mini",
        rank=1,
        label="1. gpt-4o-mini",
        summary="Fastest and cheapest option for lighter prompts.",
    ),
    ModelOption(
        model_id="gpt-4.1-mini",
        rank=2,
        label="2. gpt-4.1-mini",
        summary="Small, fast general model with stronger instruction following.",
    ),
    ModelOption(
        model_id="gpt-5-mini",
        rank=3,
        label="3. gpt-5-mini",
        summary="Balanced choice for better reasoning without flagship cost.",
    ),
    ModelOption(
        model_id="gpt-5.1",
        rank=4,
        label="4. gpt-5.1",
        summary="Stronger coding and agentic model with configurable reasoning.",
    ),
    ModelOption(
        model_id="gpt-5.4",
        rank=5,
        label="5. gpt-5.4",
        summary="Strongest curated option for complex reasoning and coding.",
    ),
)


MODEL_OPTIONS_BY_ID = {option.model_id: option for option in MODEL_OPTIONS}


def model_options_payload() -> list[dict[str, str | int]]:
    return [option.to_dict() for option in MODEL_OPTIONS]


def is_supported_model(model_name: str) -> bool:
    return model_name in MODEL_OPTIONS_BY_ID


def resolve_model_name(model_name: str | None) -> str:
    candidate = (model_name or "").strip() or settings.openai_model
    if not is_supported_model(candidate):
        raise ValueError(f"Unsupported model: {candidate}")
    return candidate


@dataclass(frozen=True)
class Settings:
    data_file: Path = BASE_DIR / os.getenv(
        "ODDS_DATA_FILE",
        "sample_odds_data - Betstamp AI Odds Agent.json",
    )
    openai_api_key: str | None = os.getenv("OPENAI_API_KEY")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    stale_minutes_threshold: int = int(os.getenv("STALE_MINUTES_THRESHOLD", "120"))
    value_edge_threshold: float = float(os.getenv("VALUE_EDGE_THRESHOLD", "0.015"))
    secret_key: str = os.getenv("FLASK_SECRET_KEY", "betstamp-dev-secret")
    basic_auth_username: str | None = os.getenv("BASIC_AUTH_USERNAME")
    basic_auth_password: str | None = os.getenv("BASIC_AUTH_PASSWORD")


settings = Settings()
