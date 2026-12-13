from __future__ import annotations
from cs329z_hw1.types import AgentResult, ParsedResponse, ToolCall, ToolSpec, AgentConfig, LMCallable
from cs329z_hw1.agent.registry import ToolRegistry

from .protocol import format_tool_result, parse_response, render_tools
import copy

_SYSTEM_PROMPT = """You are a helpful assistant that completes the user's request, using tools when they help.

How to work:
- If you can answer from what you already know or from the conversation so far, answer directly.
- Otherwise, call the one tool that gets you the information you need next. Its result will come back to you in the next message.
- Read each result, then either call another tool or give your final answer. Use as many steps as the task needs, but no more.
- Act, don't announce: if you need a tool, call it in this reply instead of saying you will.
- If a tool returns an error, read the message and fix the call or try a different approach. Don't repeat the same failing call.
- When you are done, write the final answer for the user in plain text, without any tool call. Base it on the tool results; if they don't contain the answer, say so instead of guessing.

"""


class AgentSession:
    def __init__(self, lm: LMCallable, tools: list[ToolSpec], config: AgentConfig):
        self._lm = lm
        self._registry = ToolRegistry(tools)
        self._system_prompt = _SYSTEM_PROMPT + render_tools(self._registry.schemas())
        self._config = config
        self._messages = [{"role": "system", "content": self._system_prompt}]
        self.transcript: list[dict] = []
        


    def send(self, user_message: str) -> AgentResult:
        self._messages.append({"role": "user", "content": user_message})
        self.transcript.append({"type": "user", "content": user_message})
        while True:
            response = self._lm(self._messages)
            self._messages.append({"role": "assistant", "content": response})
            self.transcript.append({"type": "assistant", "content": response})
            parsed_response = parse_response(response)
            if parsed_response.tool_call is None:
                return AgentResult(
                    text=parsed_response.text,
                    status= 'done',
                    transcript=copy.deepcopy(self.transcript)
                )
            tool_call = parsed_response.tool_call
            self.transcript.append({"type": "tool_call", "name": tool_call.name, "args": tool_call.args})
            tool_result = self._registry.execute(tool_call.name, tool_call.args)
            self._messages.append({"role": "user", "content": format_tool_result(tool_call.name, tool_result)})
            self.transcript.append({"type": "tool_result", "name": tool_call.name, "status": tool_result.status, "content": tool_result.content})