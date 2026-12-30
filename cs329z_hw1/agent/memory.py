import json
from pathlib import Path
from datetime import datetime

PROMPT_MAX_FACTS = 20  # 新 session 开头最多放几条，更早的靠 recall
PROMPT_FACT_CHARS = 300  # 每条最多放多少字符，完整的靠 recall

def write_memory(memory_path: Path, fact: str) -> None:
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    memory = read_memory(memory_path)
    curr_time = str(datetime.now())
    memory.append({"time":curr_time, "fact": fact})
    memory_path.write_text(json.dumps(memory))

def read_memory(memory_path: Path) -> list[dict]:
    if not memory_path.exists():
        return []
    return json.loads(memory_path.read_text())

def memory_prompt(memory_path: Path) -> str:
    """The newest facts, as text for the system prompt. Empty store: ""."""
    memory = read_memory(memory_path)
    if not memory:
        return ""
    lines = []
    for m in memory[-PROMPT_MAX_FACTS:]:
        fact = m["fact"]
        if len(fact) > PROMPT_FACT_CHARS:
            fact = fact[:PROMPT_FACT_CHARS] + "... (cut, call recall for the rest)"
        lines.append(f"- [{m['time'][:19]}] {fact}")
    return (
        "\n\nWhat you remember about this user from earlier conversations "
        "(oldest first; if two conflict, trust the later one; call recall to search for older ones):\n"
        + "\n".join(lines)
    )
