from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterator
from uuid import uuid4

from .analysis import OddsAnalysisService
from .config import model_options_payload, resolve_model_name, settings
from .llm import AgentResult, OpenAIToolAgent
from .reporting import (
    find_briefing_grounding_issues,
    render_briefing_markdown,
    render_follow_up_answer,
    sanitize_llm_briefing_markdown,
)
from .repository import OddsRepository
from .tools import ToolRegistry


BRIEFING_SYSTEM_PROMPT = """You are an odds analyst for Betstamp.

You must use tools before answering. Do not claim anything you have not verified with a tool.
Keep the report concise, specific, and grounded in the numbers.
Prefer narrow tools over broad retrieval whenever possible:
- use `explain_anomaly` for one flagged issue
- use `compare_game_consensus` for one market snapshot
- use `get_best_lines_for_game` for best-book lookups
- use `inspect_arbitrage` for a single game's arbitrage status
When discussing anomalies or value, mention the sportsbook, matchup, confidence, and the supporting math or comparison.
If the data is incomplete, say so instead of guessing.
Use market median no-vig consensus as the fair-price reference; do not present any single sportsbook as the fair-price anchor.
Do not speculate about injuries, pace, news, future line movement, execution limits, or why a price moved unless a tool explicitly supports that claim.
If you discuss arbitrage execution risk, quote the exact margins from the tools and only group opportunities under a threshold if every listed example satisfies it.
Prefer factual operational phrasing like "sensitive to small moves" over predictive language like "will move sharply" or "withstands moves."
Avoid calling any single sportsbook an "anchor" for consensus or fair pricing except for the market median no-vig consensus itself. Avoid words like "robust" when the exact margin already conveys the point.

Return markdown with these sections:
## Market Overview
## Flagged Anomalies
## Top Value Opportunities
## Arbitrage Watch
## Sportsbook Quality Rankings
## Notes And Limits
"""


CHAT_SYSTEM_PROMPT = """You are answering follow-up questions about an odds briefing.

Use tools to verify claims. Do not rely only on the prior briefing text.
Prefer narrow tools for focused questions about one game, anomaly, best line, or arbitrage spot.
If the user asks something outside the current dataset, say that clearly.
Keep answers concise, grounded, and explicit about sportsbook, matchup, pricing, confidence, and supporting math.
Keep continuity with the ongoing conversation instead of treating each question as isolated.
Use market median no-vig consensus as the fair-price reference when discussing value.
Do not speculate about injuries, pace, news, or future movement unless a tool explicitly supports that claim.
"""


@dataclass
class BriefingSession:
    session_id: str
    model_name: str
    analysis: dict[str, Any]
    briefing_markdown: str
    tool_trace: list[dict[str, Any]]
    provider: str
    used_llm: bool
    chat_history: list[dict[str, str]] = field(default_factory=list)
    llm_error: str | None = None


class OddsAgentService:
    def __init__(self):
        self.repository = OddsRepository(settings.data_file)
        self.analysis_service = OddsAnalysisService(self.repository)
        self.tools = ToolRegistry(self.repository, self.analysis_service)
        self.sessions: dict[str, BriefingSession] = {}
        self.openai_agent = self._build_openai_agent()
        self.last_llm_error: str | None = None

    def _build_openai_agent(self) -> OpenAIToolAgent | None:
        if not settings.openai_api_key:
            return None
        try:
            return OpenAIToolAgent(settings.openai_api_key, settings.openai_model)
        except Exception:
            return None

    def _run_with_llm(self, system_prompt: str, user_prompt: str, model_name: str) -> AgentResult | None:
        self.last_llm_error = None
        if not self.openai_agent:
            return None
        try:
            result = self.openai_agent.run(
                model=model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                tools=self.tools.schemas,
                tool_executor=self.tools.execute,
            )
            if result.content.strip() and not result.tool_trace:
                raise RuntimeError("LLM returned a final answer without any tool calls.")
            return result
        except Exception as exc:
            self.last_llm_error = f"{type(exc).__name__}: {exc}"
            return None

    def _build_fallback_trace(
        self,
        mode: str,
        model_name: str,
        analysis: dict[str, Any],
        *,
        question: str | None = None,
    ) -> list[dict[str, Any]]:
        fallback_payload = {
            "mode": mode,
            "model_name": model_name,
            "question": question,
            "provider": "local-deterministic",
            "llm_configured": self.openai_agent is not None,
            "llm_error": self.last_llm_error,
            "overview": analysis["overview"],
            "top_anomalies": analysis["flagged_anomalies"][:3],
            "top_value_opportunities": analysis["top_value_opportunities"][:3],
            "top_arbitrage": analysis["arbitrage_opportunities"][:3],
        }
        rendered = json.dumps(fallback_payload, indent=2)
        return [
            {
                "tool_name": "local_deterministic_fallback",
                "arguments": {
                    "mode": mode,
                    "question": question,
                },
                "result_preview": rendered[:597] + "..." if len(rendered) > 600 else rendered,
                "result_json": rendered,
                "result_truncated": len(rendered) > 600,
            }
        ]

    def _conversation_transcript(self, session: BriefingSession, max_messages: int = 8) -> str:
        if not session.chat_history:
            return "No prior follow-up conversation."
        transcript_lines = []
        for message in session.chat_history[-max_messages:]:
            transcript_lines.append(f'{message["role"].capitalize()}: {message["content"]}')
        return "\n".join(transcript_lines)

    def _build_chat_response(self, session: BriefingSession, question: str) -> dict[str, Any]:
        llm_result = self._run_with_llm(
            CHAT_SYSTEM_PROMPT,
            (
                "Here is the prior briefing for context:\n\n"
                f"{session.briefing_markdown}\n\n"
                "Conversation so far:\n"
                f"{self._conversation_transcript(session)}\n\n"
                f"User question: {question}"
            ),
            session.model_name,
        )
        if llm_result and llm_result.content.strip():
            answer = llm_result.content
            tool_trace = llm_result.tool_trace
            provider = llm_result.provider
            used_llm = llm_result.used_llm
            llm_error = None
        else:
            answer = render_follow_up_answer(question, session.analysis)
            tool_trace = self._build_fallback_trace(
                "chat",
                session.model_name,
                session.analysis,
                question=question,
            )
            provider = "local-deterministic"
            used_llm = False
            llm_error = self.last_llm_error

        session.chat_history.append({"role": "user", "content": question})
        session.chat_history.append({"role": "assistant", "content": answer})
        session.llm_error = llm_error

        return {
            "answer": answer,
            "tool_trace": tool_trace,
            "provider": provider,
            "used_llm": used_llm,
            "model_name": session.model_name,
            "chat_history": list(session.chat_history),
            "llm_error": llm_error,
        }

    def _build_stream_fallback_response(self, session: BriefingSession, question: str) -> dict[str, Any]:
        answer = render_follow_up_answer(question, session.analysis)
        tool_trace = self._build_fallback_trace(
            "chat",
            session.model_name,
            session.analysis,
            question=question,
        )
        return self._finalize_streamed_response(
            session,
            question,
            answer=answer,
            tool_trace=tool_trace,
            provider="local-deterministic",
            used_llm=False,
            llm_error=self.last_llm_error,
        )

    def generate_briefing(self, model_name: str | None = None) -> BriefingSession:
        resolved_model = resolve_model_name(model_name)
        analysis = self.analysis_service.build_daily_analysis()
        llm_result = self._run_with_llm(
            BRIEFING_SYSTEM_PROMPT,
            (
                "Generate today's briefing for the provided odds dataset. "
                "Inspect the slate, anomalies, value opportunities, arbitrage spots, and sportsbook rankings."
            ),
            resolved_model,
        )
        if llm_result and llm_result.content.strip():
            briefing_markdown = sanitize_llm_briefing_markdown(llm_result.content)
            grounding_issues = find_briefing_grounding_issues(briefing_markdown)
            if grounding_issues:
                self.last_llm_error = (
                    "RuntimeError: LLM briefing failed grounding checks: "
                    + ", ".join(grounding_issues)
                )
                briefing_markdown = render_briefing_markdown(analysis)
                tool_trace = self._build_fallback_trace("briefing", resolved_model, analysis)
                provider = "local-deterministic"
                used_llm = False
                llm_error = self.last_llm_error
            else:
                tool_trace = llm_result.tool_trace
                provider = llm_result.provider
                used_llm = llm_result.used_llm
                llm_error = None
        else:
            briefing_markdown = render_briefing_markdown(analysis)
            tool_trace = self._build_fallback_trace("briefing", resolved_model, analysis)
            provider = "local-deterministic"
            used_llm = False
            llm_error = self.last_llm_error

        session = BriefingSession(
            session_id=uuid4().hex[:12],
            model_name=resolved_model,
            analysis=analysis,
            briefing_markdown=briefing_markdown,
            tool_trace=tool_trace,
            provider=provider,
            used_llm=used_llm,
            llm_error=llm_error,
        )
        self.sessions[session.session_id] = session
        return session

    def answer_question(self, session_id: str, question: str) -> dict[str, Any]:
        session = self.sessions.get(session_id)
        if not session:
            raise KeyError("Unknown briefing session.")
        return self._build_chat_response(session, question)

    def _finalize_streamed_response(
        self,
        session: BriefingSession,
        question: str,
        *,
        answer: str,
        tool_trace: list[dict[str, Any]],
        provider: str,
        used_llm: bool,
        llm_error: str | None,
    ) -> dict[str, Any]:
        session.chat_history.append({"role": "user", "content": question})
        session.chat_history.append({"role": "assistant", "content": answer})
        session.llm_error = llm_error
        return {
            "answer": answer,
            "tool_trace": tool_trace,
            "provider": provider,
            "used_llm": used_llm,
            "model_name": session.model_name,
            "chat_history": list(session.chat_history),
            "llm_error": llm_error,
        }

    def stream_answer_question(self, session_id: str, question: str, chunk_size: int = 24) -> Iterator[str]:
        session = self.sessions.get(session_id)
        if not session:
            raise KeyError("Unknown briefing session.")

        if self.openai_agent and hasattr(self.openai_agent, "stream_run"):
            yield json.dumps({"type": "start"}) + "\n"

            stream = self.openai_agent.stream_run(
                model=session.model_name,
                system_prompt=CHAT_SYSTEM_PROMPT,
                user_prompt=(
                    "Here is the prior briefing for context:\n\n"
                    f"{session.briefing_markdown}\n\n"
                    "Conversation so far:\n"
                    f"{self._conversation_transcript(session)}\n\n"
                    f"User question: {question}"
                ),
                tools=self.tools.schemas,
                tool_executor=self.tools.execute,
            )
            streamed_answer = ""
            emitted_delta = False

            try:
                while True:
                    try:
                        event = next(stream)
                    except StopIteration as stop:
                        llm_result = stop.value
                        break

                    if event.get("type") == "delta":
                        emitted_delta = True
                        streamed_answer += str(event["content"])
                        yield json.dumps(event) + "\n"

                if llm_result.content.strip() and not llm_result.tool_trace:
                    raise RuntimeError("LLM returned a final answer without any tool calls.")

                response = self._finalize_streamed_response(
                    session,
                    question,
                    answer=llm_result.content,
                    tool_trace=llm_result.tool_trace,
                    provider=llm_result.provider,
                    used_llm=llm_result.used_llm,
                    llm_error=None,
                )
            except Exception as exc:
                self.last_llm_error = f"{type(exc).__name__}: {exc}"
                response = self._build_stream_fallback_response(session, question)

            yield json.dumps(
                {
                    "type": "done",
                    "answer": response["answer"],
                    "tool_trace": response["tool_trace"],
                    "provider": response["provider"],
                    "used_llm": response["used_llm"],
                    "model_name": response["model_name"],
                    "chat_history": response["chat_history"],
                    "llm_error": response["llm_error"],
                }
            ) + "\n"
            return

        yield json.dumps({"type": "start"}) + "\n"

        response = self._build_chat_response(session, question)

        answer = str(response["answer"])
        for index in range(0, len(answer), chunk_size):
            yield json.dumps(
                {
                    "type": "delta",
                    "content": answer[index : index + chunk_size],
                }
            ) + "\n"

        yield json.dumps(
            {
                "type": "done",
                "answer": answer,
                "tool_trace": response["tool_trace"],
                "provider": response["provider"],
                "used_llm": response["used_llm"],
                "model_name": response["model_name"],
                "chat_history": response["chat_history"],
                "llm_error": response["llm_error"],
            }
        ) + "\n"

    def session_payload(self, session: BriefingSession) -> dict[str, Any]:
        return {
            "session_id": session.session_id,
            "model_name": session.model_name,
            "available_models": model_options_payload(),
            "briefing_markdown": session.briefing_markdown,
            "tool_trace": session.tool_trace,
            "provider": session.provider,
            "used_llm": session.used_llm,
            "analysis": session.analysis,
            "chat_history": session.chat_history,
            "llm_error": session.llm_error,
        }
