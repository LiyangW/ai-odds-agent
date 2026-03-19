from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Generator


ToolExecutor = Callable[[str, dict[str, Any]], dict[str, Any]]


@dataclass
class AgentResult:
    content: str
    tool_trace: list[dict[str, Any]]
    provider: str
    used_llm: bool


class OpenAIToolAgent:
    def __init__(self, api_key: str, model: str):
        from openai import OpenAI

        self.client = OpenAI(api_key=api_key)
        self.default_model = model

    @staticmethod
    def _request_kwargs(
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        stream: bool = False,
    ) -> dict[str, Any]:
        return {
            "model": model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "stream": stream,
        }

    def run(
        self,
        *,
        model: str | None = None,
        system_prompt: str,
        user_prompt: str,
        tools: list[dict[str, Any]],
        tool_executor: ToolExecutor,
        max_rounds: int = 8,
    ) -> AgentResult:
        resolved_model = model or self.default_model
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        trace: list[dict[str, Any]] = []

        for _ in range(max_rounds):
            response = self.client.chat.completions.create(
                **self._request_kwargs(
                    model=resolved_model,
                    messages=messages,
                    tools=tools,
                )
            )
            message = response.choices[0].message
            if message.tool_calls:
                assistant_tool_calls: list[dict[str, Any]] = []
                tool_results: list[tuple[Any, dict[str, Any]]] = []
                for tool_call in message.tool_calls:
                    arguments = json.loads(tool_call.function.arguments or "{}")
                    result = tool_executor(tool_call.function.name, arguments)
                    rendered_result = json.dumps(result, indent=2)
                    trace.append(
                        {
                            "tool_name": tool_call.function.name,
                            "arguments": arguments,
                            "result_preview": (
                                rendered_result[:597] + "..."
                                if len(rendered_result) > 600
                                else rendered_result
                            ),
                            "result_json": rendered_result,
                            "result_truncated": len(rendered_result) > 600,
                        }
                    )
                    tool_results.append((tool_call, result))
                    assistant_tool_calls.append(
                        {
                            "id": tool_call.id,
                            "type": "function",
                            "function": {
                                "name": tool_call.function.name,
                                "arguments": tool_call.function.arguments or "{}",
                            },
                        }
                    )

                messages.append(
                    {
                        "role": "assistant",
                        "content": message.content or "",
                        "tool_calls": assistant_tool_calls,
                    }
                )
                for tool_call, result in tool_results:
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps(result),
                        }
                    )
                continue

            content = (message.content or "").strip()
            if content:
                return AgentResult(
                    content=content,
                    tool_trace=trace,
                    provider=f"openai:{resolved_model}",
                    used_llm=True,
                )

        return AgentResult(
            content="I could not complete the request within the configured tool-call budget.",
            tool_trace=trace,
            provider=f"openai:{resolved_model}",
            used_llm=True,
        )

    def stream_run(
        self,
        *,
        model: str | None = None,
        system_prompt: str,
        user_prompt: str,
        tools: list[dict[str, Any]],
        tool_executor: ToolExecutor,
        max_rounds: int = 8,
    ) -> Generator[dict[str, Any], None, AgentResult]:
        resolved_model = model or self.default_model
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        trace: list[dict[str, Any]] = []

        for _ in range(max_rounds):
            stream = self.client.chat.completions.create(
                **self._request_kwargs(
                    model=resolved_model,
                    messages=messages,
                    tools=tools,
                    stream=True,
                )
            )
            content_parts: list[str] = []
            assistant_tool_calls: dict[int, dict[str, Any]] = {}
            finish_reason: str | None = None

            for chunk in stream:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                finish_reason = choice.finish_reason or finish_reason
                delta = choice.delta

                if delta.content:
                    content_parts.append(delta.content)
                    yield {
                        "type": "delta",
                        "content": delta.content,
                    }

                if delta.tool_calls:
                    for tool_call in delta.tool_calls:
                        buffer = assistant_tool_calls.setdefault(
                            tool_call.index,
                            {
                                "id": "",
                                "type": "function",
                                "function": {
                                    "name": "",
                                    "arguments": "",
                                },
                            },
                        )
                        if tool_call.id:
                            buffer["id"] = tool_call.id
                        if tool_call.type:
                            buffer["type"] = tool_call.type
                        if tool_call.function:
                            if tool_call.function.name:
                                buffer["function"]["name"] += tool_call.function.name
                            if tool_call.function.arguments:
                                buffer["function"]["arguments"] += tool_call.function.arguments

            assistant_content = "".join(content_parts)
            ordered_tool_calls = [
                assistant_tool_calls[index]
                for index in sorted(assistant_tool_calls)
            ]
            if ordered_tool_calls or finish_reason == "tool_calls":
                messages.append(
                    {
                        "role": "assistant",
                        "content": assistant_content,
                        "tool_calls": ordered_tool_calls,
                    }
                )
                for tool_call in ordered_tool_calls:
                    arguments = json.loads(tool_call["function"]["arguments"] or "{}")
                    result = tool_executor(tool_call["function"]["name"], arguments)
                    rendered_result = json.dumps(result, indent=2)
                    trace.append(
                        {
                            "tool_name": tool_call["function"]["name"],
                            "arguments": arguments,
                            "result_preview": (
                                rendered_result[:597] + "..."
                                if len(rendered_result) > 600
                                else rendered_result
                            ),
                            "result_json": rendered_result,
                            "result_truncated": len(rendered_result) > 600,
                        }
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_call["id"],
                            "content": json.dumps(result),
                        }
                    )
                continue

            content = assistant_content.strip()
            if content:
                return AgentResult(
                    content=content,
                    tool_trace=trace,
                    provider=f"openai:{resolved_model}",
                    used_llm=True,
                )

        return AgentResult(
            content="I could not complete the request within the configured tool-call budget.",
            tool_trace=trace,
            provider=f"openai:{resolved_model}",
            used_llm=True,
        )
