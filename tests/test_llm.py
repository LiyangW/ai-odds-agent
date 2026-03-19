from __future__ import annotations

from types import SimpleNamespace

from app.llm import OpenAIToolAgent


class _RecordingCompletions:
    def __init__(self, response):
        self.calls: list[dict[str, object]] = []
        self._response = response

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def _build_agent(response) -> tuple[OpenAIToolAgent, _RecordingCompletions]:
    completions = _RecordingCompletions(response)
    agent = OpenAIToolAgent.__new__(OpenAIToolAgent)
    agent.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    agent.default_model = "gpt-5-mini"
    return agent, completions


def test_run_does_not_send_temperature_override():
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    tool_calls=[],
                    content="Hello from the model",
                )
            )
        ]
    )
    agent, completions = _build_agent(response)

    result = agent.run(
        model="gpt-5-mini",
        system_prompt="system",
        user_prompt="user",
        tools=[],
        tool_executor=lambda name, arguments: {},
    )

    assert result.content == "Hello from the model"
    assert "temperature" not in completions.calls[0]
    assert completions.calls[0]["stream"] is False


def test_stream_run_does_not_send_temperature_override():
    stream_response = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason=None,
                    delta=SimpleNamespace(content="Hello ", tool_calls=None),
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    delta=SimpleNamespace(content="world", tool_calls=None),
                )
            ]
        ),
    ]
    agent, completions = _build_agent(stream_response)

    events = list(
        agent.stream_run(
            model="gpt-5-mini",
            system_prompt="system",
            user_prompt="user",
            tools=[],
            tool_executor=lambda name, arguments: {},
        )
    )

    assert events == [{"type": "delta", "content": "Hello "}, {"type": "delta", "content": "world"}]
    assert "temperature" not in completions.calls[0]
    assert completions.calls[0]["stream"] is True
