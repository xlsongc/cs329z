from __future__ import annotations
from cs329z_hw1.types import ToolSpec, ToolResult
from jsonschema import Draft202012Validator


class ToolRegistry:
    def __init__(self, tools: list[ToolSpec]):
        self._tools = {}
        for tool in tools:
            self._tools[tool.name] = tool

    def schemas(self) -> list[dict]:
        result = []
        for spec in self._tools.values():
            result.append({"name": spec.name, "description": spec.description, "parameters": spec.parameters})
        return result

    def validate(self, name: str, args: dict) -> ToolResult | None:
        if name not in self._tools:
            available_tools = ", ".join(self._tools)
            return ToolResult(status="unknown_tool", content=f"Unknown tool '{name}'. Available tools: {available_tools}")

        spec = self._tools[name]
        errors = list(Draft202012Validator(spec.parameters).iter_errors(args))
        if errors:
            err_message = "; ".join(e.message for e in errors)
            return ToolResult(status="invalid_args", content=f"Invalid arguments for '{name}', {err_message}")
        return None

    def execute(self, name: str, args: dict) -> ToolResult:
        validate_result = self.validate(name, args)
        if validate_result is not None:
            return validate_result
        else:
            try:
                func = self._tools[name].fn
                result_func = func(**args)
                return ToolResult(status="ok", content=str(result_func))
            except Exception as e:
                return ToolResult(status="tool_error", content=f"Tool '{name}' raised {type(e).__name__}: {e}")