import json

import pytest

from app.llm import AgentResult
from app.evals import build_deterministic_agent_service, run_agent_eval


def test_agent_eval_covers_required_behaviors():
    report = run_agent_eval(build_deterministic_agent_service())

    assert report.provider == "local-deterministic"
    assert report.used_llm is False
    assert report.summary["total"] == 6

    statuses = report.status_map()
    assert statuses["briefing-structure"] == "pass"
    assert statuses["stale-lines"] == "pass"
    assert statuses["outlier-price"] == "pass"
    assert statuses["arbitrage"] == "pass"
    assert statuses["best-line"] == "pass"
    assert statuses["out-of-scope"] == "pass"

    markdown = report.to_markdown()
    assert "| case_id | kind | status | score |" in markdown
    assert "briefing-structure" in markdown
    assert "best-line" in markdown


def test_best_line_case_records_the_structured_gap():
    report = run_agent_eval(build_deterministic_agent_service())
    outcome = next(case for case in report.outcomes if case.case_id == "best-line")

    assert outcome.status == "pass"
    assert "Denver Nuggets @ Milwaukee Bucks" in outcome.observed_excerpt
    assert "consensus fair moneyline" in outcome.observed_excerpt
    assert "PointsBet" in outcome.observed_excerpt
    assert "BetMGM" in outcome.observed_excerpt


def test_agent_falls_back_when_llm_call_fails():
    service = build_deterministic_agent_service()

    class FailingAgent:
        def run(self, **_: object) -> object:
            raise RuntimeError("network down")

    service.openai_agent = FailingAgent()

    session = service.generate_briefing()
    assert session.provider == "local-deterministic"
    assert session.used_llm is False
    assert session.llm_error == "RuntimeError: network down"
    assert session.tool_trace[0]["tool_name"] == "local_deterministic_fallback"

    answer = service.answer_question(session.session_id, "Is there arbitrage?")
    assert answer["provider"] == "local-deterministic"
    assert answer["used_llm"] is False
    assert answer["llm_error"] == "RuntimeError: network down"
    assert answer["tool_trace"][0]["tool_name"] == "local_deterministic_fallback"


def test_agent_falls_back_when_llm_returns_toolless_final_answer():
    service = build_deterministic_agent_service()

    class ToollessAgent:
        def run(self, **_: object) -> AgentResult:
            return AgentResult(
                content="Ungrounded answer",
                tool_trace=[],
                provider="fake-llm",
                used_llm=True,
            )

    service.openai_agent = ToollessAgent()

    session = service.generate_briefing()
    assert session.provider == "local-deterministic"
    assert session.used_llm is False
    assert session.llm_error == "RuntimeError: LLM returned a final answer without any tool calls."
    assert session.tool_trace[0]["tool_name"] == "local_deterministic_fallback"


def test_selected_model_is_used_for_briefing_and_follow_up_chat():
    service = build_deterministic_agent_service()
    seen_models: list[str] = []

    class RecordingAgent:
        def run(self, **kwargs: object) -> AgentResult:
            seen_models.append(str(kwargs["model"]))
            return AgentResult(
                content="Tool-backed answer",
                tool_trace=[{"tool_name": "list_games", "arguments": {}, "result_preview": "{}", "result_json": "{}", "result_truncated": False}],
                provider=f'openai:{kwargs["model"]}',
                used_llm=True,
            )

    service.openai_agent = RecordingAgent()

    session = service.generate_briefing(model_name="gpt-5.1")
    answer = service.answer_question(session.session_id, "Is there arbitrage?")

    assert session.model_name == "gpt-5.1"
    assert service.session_payload(session)["model_name"] == "gpt-5.1"
    assert answer["model_name"] == "gpt-5.1"
    assert seen_models == ["gpt-5.1", "gpt-5.1"]


def test_generate_briefing_rejects_unsupported_model():
    service = build_deterministic_agent_service()

    with pytest.raises(ValueError, match="Unsupported model"):
        service.generate_briefing(model_name="not-a-real-model")


def test_chat_history_persists_across_multiple_follow_ups():
    service = build_deterministic_agent_service()
    session = service.generate_briefing()

    first = service.answer_question(session.session_id, "Is there arbitrage?")
    second = service.answer_question(session.session_id, "Which books should I avoid tonight?")

    assert len(first["chat_history"]) == 2
    assert len(second["chat_history"]) == 4
    assert second["chat_history"][0]["role"] == "user"
    assert second["chat_history"][1]["role"] == "assistant"
    assert second["chat_history"][2]["content"] == "Which books should I avoid tonight?"


def test_stream_answer_question_emits_incremental_events_and_history():
    service = build_deterministic_agent_service()
    session = service.generate_briefing()

    events = [json.loads(chunk) for chunk in service.stream_answer_question(session.session_id, "Is there arbitrage?", chunk_size=12)]

    assert events[0]["type"] == "start"
    assert events[-1]["type"] == "done"
    deltas = "".join(event["content"] for event in events if event["type"] == "delta")
    assert deltas == events[-1]["answer"]
    assert events[-1]["chat_history"][0]["role"] == "user"
    assert events[-1]["chat_history"][1]["role"] == "assistant"


def test_stream_answer_question_uses_real_llm_stream_deltas_when_available():
    service = build_deterministic_agent_service()

    class StreamingAgent:
        def stream_run(self, **kwargs: object):
            assert kwargs["model"] == "gpt-5.1"
            yield {"type": "delta", "content": "Hello "}
            yield {"type": "delta", "content": "world"}
            return AgentResult(
                content="Hello world",
                tool_trace=[{"tool_name": "list_games", "arguments": {}, "result_preview": "{}", "result_json": "{}", "result_truncated": False}],
                provider="openai:gpt-5.1",
                used_llm=True,
            )

        def run(self, **kwargs: object) -> AgentResult:
            return AgentResult(
                content="Briefing",
                tool_trace=[{"tool_name": "get_market_overview", "arguments": {}, "result_preview": "{}", "result_json": "{}", "result_truncated": False}],
                provider=f'openai:{kwargs["model"]}',
                used_llm=True,
            )

    service.openai_agent = StreamingAgent()
    session = service.generate_briefing(model_name="gpt-5.1")
    events = [json.loads(chunk) for chunk in service.stream_answer_question(session.session_id, "Say hi", chunk_size=4)]

    assert events[0]["type"] == "start"
    assert "used_llm" not in events[0]
    assert "provider" not in events[0]
    assert [event["content"] for event in events if event["type"] == "delta"] == ["Hello ", "world"]
    assert events[-1]["type"] == "done"
    assert events[-1]["answer"] == "Hello world"
    assert events[-1]["provider"] == "openai:gpt-5.1"
    assert events[-1]["used_llm"] is True


def test_stream_answer_question_falls_back_after_partial_llm_stream_failure():
    service = build_deterministic_agent_service()

    class PartiallyFailingStreamingAgent:
        def run(self, **kwargs: object) -> AgentResult:
            return AgentResult(
                content="Briefing",
                tool_trace=[{"tool_name": "get_market_overview", "arguments": {}, "result_preview": "{}", "result_json": "{}", "result_truncated": False}],
                provider=f'openai:{kwargs["model"]}',
                used_llm=True,
            )

        def stream_run(self, **_: object):
            yield {"type": "delta", "content": "Partial answer"}
            raise RuntimeError("stream broke")

    service.openai_agent = PartiallyFailingStreamingAgent()
    session = service.generate_briefing(model_name="gpt-5.1")
    events = [json.loads(chunk) for chunk in service.stream_answer_question(session.session_id, "Is there arbitrage?", chunk_size=4)]

    assert events[0] == {"type": "start"}
    assert [event["content"] for event in events if event["type"] == "delta"] == ["Partial answer"]
    assert events[-1]["type"] == "done"
    assert events[-1]["provider"] == "local-deterministic"
    assert events[-1]["used_llm"] is False
    assert events[-1]["tool_trace"][0]["tool_name"] == "local_deterministic_fallback"
    assert events[-1]["llm_error"] == "RuntimeError: stream broke"
    assert events[-1]["answer"].startswith("Best arbitrage spots from the current slate:")
