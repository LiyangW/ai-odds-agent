from __future__ import annotations

import re
from typing import Any


def _normalize_text(value: str) -> str:
    return "".join(character if character.isalnum() or character.isspace() else " " for character in value.lower())


def _game_query_tokens(card: dict[str, Any]) -> set[str]:
    tokens: set[str] = {_normalize_text(card["matchup"]).strip()}
    for team_name in (card["home_team"], card["away_team"]):
        normalized = _normalize_text(team_name).strip()
        parts = [part for part in normalized.split() if part]
        if not normalized:
            continue
        tokens.add(normalized)
        if parts:
            tokens.add(parts[-1])
        if len(parts) >= 2:
            tokens.add(" ".join(parts[-2:]))
    return {token for token in tokens if token}


def _format_signal_line(item: dict[str, Any]) -> str:
    line = f'- {item["summary"]}'
    confidence = item.get("confidence")
    if confidence is not None:
        line += f" Confidence: {confidence:.2f}."
    math_summary = item.get("math_summary")
    if math_summary:
        line += f" Math: {math_summary}"
    return line


def _highest_confidence_summary(item: dict[str, Any]) -> str:
    signal_type = item.get("type")
    if not signal_type and "profit_margin_pct" in item:
        signal_type = "arbitrage"
    signal_type = signal_type or "signal"

    source = item.get("sportsbook")
    if not source and item.get("home_book") and item.get("away_book"):
        source = f'{item["home_book"]} / {item["away_book"]}'
    source = source or "the available books"

    matchup = item.get("matchup", "the current slate")
    confidence = item.get("confidence", 0)
    return f"- Strongest signal: {signal_type} on {matchup} at {source} with confidence {confidence:.2f}."


def sanitize_llm_briefing_markdown(markdown: str) -> str:
    sanitized_lines: list[str] = []
    for line in markdown.splitlines():
        updated = line
        updated = re.sub(
            r"Margins under\s*~?1%(?=\s|\b)",
            "Margins under ~1.5%",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"Use Pinnacle as the anchor for fair prices\.?",
            "Use market median no-vig consensus as the fair-price anchor. Pinnacle is the sharpest reference book.",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"good anchor for consensus",
            "good sharp reference alongside the market consensus",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"reference anchor",
            "reference point",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"may move sharply when updated",
            "may change when updated",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"robust enough to withstand small moves",
            "the largest listed margin, but still verify both legs before betting",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"relatively robust to small price moves",
            "the largest theoretical cushion on the slate",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"offers a robust\s+([0-9]+(?:\.[0-9]+)?)%\s+theoretical margin",
            r"offers the largest \1% theoretical margin on the slate",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"(could be|may reflect)\s+injury/?pace info\s+or just mispricing\.?",
            "is a clear outlier versus consensus.",
            updated,
            flags=re.IGNORECASE,
        )
        updated = re.sub(
            r"(could be|may reflect)\s+injury info\s+or just mispricing\.?",
            "is a clear outlier versus consensus.",
            updated,
            flags=re.IGNORECASE,
        )
        sanitized_lines.append(updated)
    return "\n".join(sanitized_lines)


def find_briefing_grounding_issues(markdown: str) -> list[str]:
    lowered = markdown.lower()
    issues: list[str] = []
    if "injury/pace info" in lowered or "injury info or just mispricing" in lowered:
        issues.append("unsupported external-context speculation")
    if "use pinnacle as the anchor for fair prices" in lowered:
        issues.append("incorrect fair-price methodology")
    if "margins under ~1%" in lowered and "min @ sac" in lowered:
        issues.append("inconsistent arbitrage threshold wording")
    return issues


def render_briefing_markdown(analysis: dict[str, Any]) -> str:
    overview = analysis["overview"]
    top_books = analysis["sportsbook_rankings"][:3]
    bottom_books = analysis["sportsbook_rankings"][-3:]
    anomaly_lines = analysis["flagged_anomalies"][:6]
    value_lines = analysis["top_value_opportunities"][:5]
    arb_lines = analysis["arbitrage_opportunities"][:3]

    lines = [
        "# Daily Odds Briefing",
        "",
        "## Market Overview",
        (
            f'- Slate size: {overview["game_count"]} games across '
            f'{overview["sportsbook_count"]} sportsbooks.'
        ),
        (
            f'- Anomalies flagged: {overview["flagged_anomaly_count"]}. '
            f'Value looks: {overview["value_opportunity_count"]}. '
            f'Arbitrage spots: {overview["arbitrage_count"]}.'
        ),
    ]

    if top_books:
        lines.append(
            f'- Sharpest book by average vig: {top_books[0]["sportsbook"]} '
            f'({top_books[0]["average_vig_pct"]}% avg vig).'
        )
    if bottom_books:
        lines.append(
            f'- Weakest book on price/reliability: {bottom_books[-1]["sportsbook"]} '
            f'({bottom_books[-1]["average_vig_pct"]}% avg vig, '
            f'{bottom_books[-1]["stale_flags"]} stale flags).'
        )
    highest_confidence = overview.get("highest_confidence_signal")
    if highest_confidence:
        lines.append(_highest_confidence_summary(highest_confidence))

    lines.extend(["", "## Flagged Anomalies"])
    if anomaly_lines:
        for flag in anomaly_lines:
            lines.append(_format_signal_line(flag))
    else:
        lines.append("- No major anomalies were flagged.")

    lines.extend(["", "## Top Value Opportunities"])
    if value_lines:
        for value in value_lines:
            lines.append(_format_signal_line(value))
    else:
        lines.append("- No value opportunities cleared the configured threshold.")

    lines.extend(["", "## Arbitrage Watch"])
    if arb_lines:
        for arb in arb_lines:
            lines.append(_format_signal_line(arb))
    else:
        lines.append("- No cross-book moneyline arbitrage was detected.")

    lines.extend(["", "## Sportsbook Quality Rankings"])
    for ranking in top_books:
        lines.append(
            f'- {ranking["summary"]} Confidence: {ranking.get("confidence", 0):.2f}.'
        )
    if bottom_books:
        for ranking in bottom_books:
            lines.append(
                f'- Watch closely: {ranking["summary"]} Confidence: {ranking.get("confidence", 0):.2f}.'
            )

    lines.extend(
        [
            "",
            "## Notes And Limits",
            "- All calculations are based on the provided sample dataset.",
            "- Moneyline value uses consensus no-vig fair probabilities, not raw average odds.",
            "- Stale-line detection is timestamp-driven, so it will not catch fresh but incorrect prices.",
        ]
    )
    return "\n".join(lines)


def render_follow_up_answer(question: str, analysis: dict[str, Any]) -> str:
    lowered = _normalize_text(question).strip()
    if "avoid" in lowered or "worst book" in lowered:
        bottom = analysis["sportsbook_rankings"][-3:]
        lines = ["Books I would watch most carefully tonight:"]
        for ranking in bottom:
            lines.append(
                f'- {ranking["sportsbook"]}: {ranking["average_vig_pct"]}% average vig, '
                f'{ranking["stale_flags"]} stale flags, {ranking["outlier_flags"]} outlier flags, '
                f'confidence {ranking.get("confidence", 0):.2f}.'
            )
        return "\n".join(lines)

    if "arbitrage" in lowered:
        arbs = analysis["arbitrage_opportunities"][:5]
        if not arbs:
            return "No arbitrage opportunities are present in the current analysis."
        lines = ["Best arbitrage spots from the current slate:"]
        for arb in arbs:
            lines.append(
                f'- {arb["matchup"]}: {arb["home_book"]} {arb["home_team"]} {arb["home_odds"]}, '
                f'{arb["away_book"]} {arb["away_team"]} {arb["away_odds"]}, '
                f'locked margin {arb["profit_margin_pct"]}%, confidence {arb.get("confidence", 0):.2f}.'
            )
        return "\n".join(lines)

    if "value" in lowered or "best odds" in lowered:
        values = analysis["top_value_opportunities"][:5]
        if not values:
            return "No value opportunities cleared the current threshold."
        lines = ["Top value spots from the current analysis:"]
        for value in values:
            lines.append(
                f'- {value["matchup"]}: {value["sportsbook"]} {value["side"]} {value["odds"]} '
                f'vs fair {value["consensus_fair_odds"]} ({value["edge_pct"]}% edge, '
                f'confidence {value.get("confidence", 0):.2f}).'
            )
        return "\n".join(lines)

    for card in analysis["game_cards"]:
        tokens = _game_query_tokens(card)
        if any(token in lowered for token in tokens):
            if "best line" in lowered or "best lines" in lowered:
                best_lines = card["best_lines"]
                lines = [
                    f'{card["matchup"]}: consensus fair moneyline is '
                    f'{card["home_team"]} {card["consensus_moneyline"][card["home_team"]]["fair_odds"]} '
                    f'and {card["away_team"]} {card["consensus_moneyline"][card["away_team"]]["fair_odds"]}.',
                    (
                        f'Moneyline best books: {card["home_team"]} at '
                        f'{best_lines["moneyline"][card["home_team"]]["sportsbook"]} '
                        f'{best_lines["moneyline"][card["home_team"]]["odds"]}; '
                        f'{card["away_team"]} at '
                        f'{best_lines["moneyline"][card["away_team"]]["sportsbook"]} '
                        f'{best_lines["moneyline"][card["away_team"]]["odds"]}.'
                    ),
                    (
                        f'Spread best books: {card["home_team"]} '
                        f'{best_lines["spread"][card["home_team"]]["line"]} '
                        f'at {best_lines["spread"][card["home_team"]]["sportsbook"]}; '
                        f'{card["away_team"]} '
                        f'{best_lines["spread"][card["away_team"]]["line"]} '
                        f'at {best_lines["spread"][card["away_team"]]["sportsbook"]}.'
                    ),
                    (
                        f'Total best books: over {best_lines["total"]["over"]["line"]} '
                        f'at {best_lines["total"]["over"]["sportsbook"]}; '
                        f'under {best_lines["total"]["under"]["line"]} '
                        f'at {best_lines["total"]["under"]["sportsbook"]}.'
                    ),
                ]
                market_math = best_lines.get("market_math", {})
                if market_math:
                    lines.append(
                        f'Market vig context: moneyline {market_math.get("moneyline_median_vig_pct", 0):.2f}%, '
                        f'spread {market_math.get("spread_median_vig_pct", 0):.2f}%, '
                        f'total {market_math.get("total_median_vig_pct", 0):.2f}%.'
                    )
                return "\n".join(lines)

            if "flag" in lowered or "anomal" in lowered:
                if not card["flags"]:
                    return (
                        f'{card["matchup"]} was not flagged in the current briefing. '
                        f'Consensus fair moneyline is {card["home_team"]} '
                        f'{card["consensus_moneyline"][card["home_team"]]["fair_odds"]} '
                        f'and {card["away_team"]} {card["consensus_moneyline"][card["away_team"]]["fair_odds"]}.'
                    )

            lines = [
                f'{card["matchup"]}: consensus fair moneyline is '
                f'{card["home_team"]} {card["consensus_moneyline"][card["home_team"]]["fair_odds"]} '
                f'and {card["away_team"]} {card["consensus_moneyline"][card["away_team"]]["fair_odds"]}.',
            ]
            market_math = card.get("market_math", {})
            if market_math:
                lines.append(
                    f'Market vig: moneyline {market_math.get("moneyline_median_vig_pct", 0):.2f}%, '
                    f'spread {market_math.get("spread_median_vig_pct", 0):.2f}%, '
                    f'total {market_math.get("total_median_vig_pct", 0):.2f}%.'
                )
            if card["flags"]:
                lines.append("Related flags:")
                for flag in card["flags"][:3]:
                    lines.append(_format_signal_line(flag))
            else:
                lines.append("No major anomalies were flagged for this game.")
            return "\n".join(lines)

    return (
        "I could not map that question cleanly to the current briefing without an LLM. "
        "Try asking about a game, arbitrage, value opportunities, or which books to avoid."
    )
