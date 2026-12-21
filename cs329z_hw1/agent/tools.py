from cs329z_hw1.cardinal import CARDINAL_TOOLS, cardinal_spec
from cs329z_hw1.types import ToolSpec


def _not_ready(name):
    def stub(**kwargs):
        raise NotImplementedError(f"Tool {name} is not implemented yet.")
    return stub


def build_cardinal_tools() -> list[ToolSpec]:
    specs = []
    for name in CARDINAL_TOOLS:
        specs.append(cardinal_spec(name, f"{name} is not available yet.", _not_ready(name)))
    return specs
