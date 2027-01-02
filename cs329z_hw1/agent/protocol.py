from __future__ import annotations

import json


from cs329z_hw1.types import ParsedResponse, ToolCall, ToolResult


OPEN_TAG = "<tool_call>"
CLOSE_TAG = "</tool_call>"

_RULES = r"""Rules:
- Write a JSON object with the tool's name and its arguments, and put it between the tags <tool_call> and </tool_call>. 
- You can only call one tool per reply. The arguments must be valid according to the tool's JSON schema. 
- After a tool call, end your reply. Do not write another call or an answer after </tool_call>. The result comes in the next message: read it, then call another tool or write the final answer.
- For numbers use JSON numbers, not strings. For example, use 3.14, not "3.14". 
- For booleans, use true or false, not "true" or "false". for " in strings, use \", not ". 
- Use new lines using \n, and use \\ for \.
- When you don't need to call a tool, write your reply without any <tool_call> tags.
"""



def _skip_whitespace(text: str, pos: int) -> int:
    # Returns the index of the first non-whitespace character at or after pos, or len(text) if there is none.
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos

def _error(text: str, message: str) -> ParsedResponse:
    return ParsedResponse(text=text.strip(), tool_call=None, error=message)


def render_tools(schemas: list[dict]) -> str:
# Text for the system prompt that describes the tools in registry.schemas() and how to call them.
    tool_lines = []
    for schema in schemas:
        tool_lines.append(json.dumps(schema))
    tools_text = "\n".join(tool_lines)

    example = format_tool_call("", ToolCall(name="add", args={"a": 3, "b": 4.5}))

    return f"""The following tools are available. Each tool has a name, a description, and a JSON schema for its arguments. 
{tools_text}
The following is an example of how to call a tool.
{example}
In order to call a tool, Follow these rules:
{_RULES}
"""
def looks_like_call(text: str) -> bool:
    """True if the reply has a JSON object with "name" and "args", e.g. a tool call without tags."""
    k = text.find("{")
    if k == -1:
        return False
    try:
        obj, end = json.JSONDecoder().raw_decode(text, k)
    except (json.JSONDecodeError, RecursionError):
        return False
    return isinstance(obj, dict) and "name" in obj and "args" in obj

def parse_response(text: str) -> ParsedResponse:
    # Returnsthereply’stext (the reply with the call removed and surrounding whitespace stripped) and its tool_call
    # (a ToolCall with a name and an args dict, or None). A reply may contain at most one call. For a reply with several calls, or a call you cannot parse, set error and
    # return no call. Never raise.
    i = text.find(OPEN_TAG)
    if i == -1:
        j = text.find(CLOSE_TAG)
        if j!= -1:
            message = 'Your reply is missing the opening tag "<tool_call>": write {"name": "<tool name>", "args": {...}} between tag <tool_call> and </tool_call>. With args as a JSON object.'
            return _error(text=text, message=message)
        return ParsedResponse(text=text.strip(), tool_call=None, error=None)
    pos = _skip_whitespace(text, i + len(OPEN_TAG))
    decoder = json.JSONDecoder()
    try:
        obj, end = decoder.raw_decode(text, pos)
    except (json.JSONDecodeError, RecursionError):
        message = "The JSON format is invalid or the recursive structure is too deep"
        return _error(text=text, message=message)
    pos = _skip_whitespace(text, end)
    if not text.startswith(CLOSE_TAG, pos):
        message = "The <tool_call> tag is missing its closing tag </tool_call>"
        return _error(text=text, message=message)
    after = pos + len(CLOSE_TAG)
    if text.find(OPEN_TAG, after) != -1:
        message = "Your reply has more than one <tool_call>. Make exactly one tool call per reply."
        return _error(text=text, message=message)
    if isinstance(obj, dict) and "args" not in obj and "arguments" in obj:
        obj["args"] = obj["arguments"]
    if not isinstance(obj, dict) or not isinstance(obj.get("name"), str) or not isinstance(obj.get("args"), dict):
        message = 'The tool call is invalid: write {"name": "<tool name>", "args": {...}} between tag <tool_call> and </tool_call>. With args as a JSON object.'
        return _error(text=text, message=message)
    text_without_call = text[:i] + text[after:]
    return ParsedResponse(text=text_without_call.strip(), tool_call=ToolCall(name=obj["name"], args=obj["args"]), error=None)



def format_tool_call(text: str, call: ToolCall) -> str:
    # Writes a reply containing text and call in your format. Parsing it must give back the same name and args, with their JSON types.
    payload = json.dumps({"name": call.name, "args": call.args})
    block = f"{OPEN_TAG}{payload}{CLOSE_TAG}"
    text = text.strip()
    if not text:
        return block
    return f"{text}\n\n{block}"

def format_tool_result(name: str, result: ToolResult) -> str:
    "Writes the message that shows the model a tool's result"

    return f"<tool_result name={name} status={result.status}>\n{result.content}\n</tool_result>"
