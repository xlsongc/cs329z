from __future__ import annotations

import json


from cs329z_hw1.types import ParsedResponse, ToolCall


OPEN_TAG = "<tool_call>"
CLOSE_TAG = "</tool_call>"



def _skip_whitespace(text: str, pos: int) -> int:
    # Returns the index of the first non-whitespace character at or after pos, or len(text) if there is none.
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos


def render_tools(schemas: list[dict]) -> str:
# Text for the system prompt that describes the tools in registry.schemas() and how to call them.
    return


def parse_response(text: str) -> ParsedResponse:
    # Returnsthereply’stext (the reply with the call removed and surrounding whitespace stripped) and its tool_call
    # (a ToolCall with a name and an args dict, or None). A reply may contain at most one call. For a reply with several calls, or a call you cannot parse, set error and
    # return no call. Never raise.
    i = text.find(OPEN_TAG)
    if i == -1:
        return ParsedResponse(text=text.strip(), tool_call=None, error=None)
    pos = _skip_whitespace(text, i + len(OPEN_TAG))
    decoder = json.JSONDecoder()
    try:
        obj, end = decoder.raw_decode(text, pos)
    except json.JSONDecodeError:
        return ParsedResponse(text=text.strip(), tool_call=None, error="invalid JSON")
    left_text = text[end:].strip()
    sec_tag = left_text.find(OPEN_TAG)
    if sec_tag != -1:
        return ParsedResponse(text=left_text, tool_call=None, error="multiple calls")
    if not isinstance(obj, dict) or not isinstance(obj.get("name"), str) or not isinstance(obj.get("args"), dict):
        return ParsedResponse(text=text[:i].strip(), tool_call=None, error="invalid tool call")
    return ParsedResponse(text=text[:i].strip(), tool_call=ToolCall(name=obj["name"], args=obj["args"]), error=None)



def format_tool_call(text: str, call:ToolCall) -> str:
    # Writes a reply containing text and call in your format. Parsing it must give back the same name and args, with their JSON types.
    payload = json.dumps({"name": call.name, "args": call.args})
    block = f"{OPEN_TAG}{payload}{CLOSE_TAG}"
    text = text.strip()
    if not text:
        return block
    return f"{text}\n\n{block}"
