from kruggar.tools.base import Tool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self._tools.values()]


def default_registry() -> ToolRegistry:
    from kruggar.tools.builtin_memory import MemoryForget, MemorySave, MemorySearch
    from kruggar.tools.builtin_reminders import ReminderCancel, ReminderCreate, ReminderList
    from kruggar.tools.builtin_time import CurrentDateTime

    reg = ToolRegistry()
    for t in (CurrentDateTime(), MemorySave(), MemorySearch(), MemoryForget(), ReminderCreate(), ReminderList(), ReminderCancel()):
        reg.register(t)
    return reg
