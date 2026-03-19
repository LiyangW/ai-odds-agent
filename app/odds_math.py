from __future__ import annotations


def american_to_implied_probability(odds: int | float) -> float:
    if odds == 0:
        raise ValueError("American odds cannot be zero.")
    if odds < 0:
        return abs(odds) / (abs(odds) + 100)
    return 100 / (odds + 100)


def two_way_vig(first_odds: int | float, second_odds: int | float) -> float:
    return american_to_implied_probability(first_odds) + american_to_implied_probability(second_odds) - 1


def no_vig_probabilities(first_odds: int | float, second_odds: int | float) -> tuple[float, float]:
    first_prob = american_to_implied_probability(first_odds)
    second_prob = american_to_implied_probability(second_odds)
    total = first_prob + second_prob
    return first_prob / total, second_prob / total


def probability_to_american(probability: float) -> int:
    if probability <= 0 or probability >= 1:
        raise ValueError("Probability must be between 0 and 1.")
    if probability >= 0.5:
        return round(-100 * probability / (1 - probability))
    return round(100 * (1 - probability) / probability)


def better_moneyline_odds(first_odds: int, second_odds: int) -> int:
    if american_to_implied_probability(first_odds) <= american_to_implied_probability(second_odds):
        return first_odds
    return second_odds
