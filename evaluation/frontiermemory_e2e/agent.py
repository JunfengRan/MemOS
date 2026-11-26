"""Harbor's Terminus-2 with MemOS project memory placed ahead of the task instruction.

`--ak memory_file=/abs/MEMORY.md` puts that file's text before the instruction, the way
FrontierMemory's Codex adapter seeds memory into the developer instructions. Without it
the agent is the no-memory control and is otherwise identical. Both conditions run
deepseek-v4.1-flash-1017 through LiteLLM's OpenAI-compatible client.

    harbor run -p <task> -e docker \\
        --agent-import-path evaluation.frontiermemory_e2e.agent:MemosTerminus2 \\
        -m openai/deepseek-v4.1-flash-1017 --ak api_base=$OPENAI_API_BASE \\
        --ak memory_file=/abs/path/MEMORY.md
"""

from __future__ import annotations

import hashlib

from pathlib import Path
from typing import Any

from harbor.agents.terminus_2.terminus_2 import Terminus2, Terminus2Options
from pydantic import Field


# LiteLLM does not know the gateway's model; give it a context window and the prices the
# Add ledger uses, so summarization triggers sensibly and cost is filled in.
MODEL_INFO = {
    "max_input_tokens": 128_000,
    "max_output_tokens": 8_192,
    "input_cost_per_token": 3e-7,
    "output_cost_per_token": 1.2e-6,
}
SEPARATOR = "\n\n---\n\n# Task\n\n"


def with_memory(instruction: str, memory: str | None) -> str:
    """The instruction the agent sees: memory first when there is any."""
    return f"{memory.rstrip()}{SEPARATOR}{instruction}" if memory else instruction


class MemosTerminus2Options(Terminus2Options):
    memory_file: str | None = Field(default=None, description="MEMORY.md shown before the task.")


class MemosTerminus2(Terminus2):
    options_model = MemosTerminus2Options
    options: MemosTerminus2Options

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("model_info", MODEL_INFO)
        super().__init__(*args, **kwargs)
        path = self.options.memory_file
        self._memory = Path(path).read_text() if path else None

    @staticmethod
    def name() -> str:
        return "memos-terminus-2"

    async def run(self, instruction: str, environment: Any, context: Any) -> None:
        if self._memory is not None:
            digest = hashlib.sha256(self._memory.encode()).hexdigest()
            context.metadata = {
                **(context.metadata or {}),
                "memos_memory": {"sha256": digest, "chars": len(self._memory)},
            }
        await super().run(with_memory(instruction, self._memory), environment, context)
