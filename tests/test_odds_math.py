import pytest

from app.odds_math import (
    american_to_implied_probability,
    better_moneyline_odds,
    no_vig_probabilities,
    probability_to_american,
    two_way_vig,
)


def test_american_to_implied_probability():
    assert round(american_to_implied_probability(-150), 4) == 0.6
    assert round(american_to_implied_probability(200), 4) == 0.3333


def test_two_way_vig():
    assert round(two_way_vig(-110, -110), 4) == 0.0476


def test_no_vig_probabilities_sum_to_one():
    home, away = no_vig_probabilities(-110, -110)
    assert round(home + away, 8) == 1
    assert round(home, 4) == 0.5
    assert round(away, 4) == 0.5


def test_probability_to_american_round_trip():
    assert probability_to_american(0.6) == -150
    assert probability_to_american(1 / 3) == 200


@pytest.mark.parametrize(
    ("first_odds", "second_odds"),
    [
        (-110, -110),
        (-121, 165),
        (118, -112),
        (-190, 196),
    ],
)
def test_no_vig_probabilities_normalize_and_round_trip_to_american(first_odds: int, second_odds: int):
    first_probability, second_probability = no_vig_probabilities(first_odds, second_odds)

    assert first_probability + second_probability == pytest.approx(1.0, abs=1e-12)
    assert american_to_implied_probability(probability_to_american(first_probability)) == pytest.approx(
        first_probability,
        abs=0.003,
    )
    assert american_to_implied_probability(probability_to_american(second_probability)) == pytest.approx(
        second_probability,
        abs=0.003,
    )


def test_better_moneyline_odds_prefers_the_lower_implied_probability():
    assert better_moneyline_odds(165, 150) == 165
    assert better_moneyline_odds(-102, -110) == -102
