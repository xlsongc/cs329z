import json
from pathlib import Path
from datetime import datetime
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

