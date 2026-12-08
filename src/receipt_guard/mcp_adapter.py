"""Async tool and turn adapters with no SDK dependency."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Generic, TypeVar

from . import Action, Decision, ReceiptGuard, rules

SEPARATORS = (".", "__", "_", "-")
_CANONICAL_TOOLS = rules.OBSERVED_TOOLS | {rules.BUNDLE, rules.CLAIM_DONE, rules.LIST_DOCUMENTS}
_ALIASES = {
    canonical.replace(".", separator, 1): canonical
    for canonical in _CANONICAL_TOOLS
    for separator in SEPARATORS
}

ToolCall = Callable[[str, rules.Args], Awaitable[object]]
T = TypeVar("T")


def registered_names(names: Iterable[str]) -> dict[str, str]:
    """Resolve advertised names. The first registered alias takes precedence."""
    resolved = {}
    for name in names:
        if canonical := _ALIASES.get(name):
            resolved.setdefault(canonical, name)
    return resolved


def recheck_receipt(decision: Decision, names: Mapping[str, str]) -> dict:
    """Render a blocked write in a single structured MCP response."""
    payload = {
        "status": decision.action.value,
        "write_performed": False,
        "message": decision.message,
        "fields": list(decision.fields),
    }
    if decision.read_tool in names:
        payload["read_tool"] = names[decision.read_tool]
        payload["read_arguments"] = decision.read_args
    if decision.action_tool in names:
        payload["action_tool"] = names[decision.action_tool]
    return {"structuredContent": payload}


class ToolAdapter:
    """Wrap an async callable and use the names visible at the runner boundary."""

    def __init__(self, guard: ReceiptGuard, call: ToolCall, names: Iterable[str]) -> None:
        self.guard = guard
        self._call = call
        self.names = registered_names(names)

    async def __call__(self, name: str, args: rules.Args) -> object:
        canonical = _ALIASES.get(name)
        if canonical is None:
            return await self._call(name, args)
        decision = self.guard.before_write(canonical, args)
        if decision.action == Action.REQUEST_RECHECK:
            self.guard.record_outcome(decision)
            return recheck_receipt(decision, self.names)

        call_id = self.guard.next_call_id()
        try:
            receipt = await self._call(name, args)
        except (Exception, asyncio.CancelledError) as exc:
            self.guard.record_outcome(decision, exc)
            raise
        self.guard.record_outcome(decision, receipt)
        self.guard.observe(canonical, args, receipt, source_call_id=call_id)
        return receipt


@dataclass(frozen=True)
class TurnResult(Generic[T]):
    output: T
    final: bool = True


async def run_guarded(
    tools: ToolAdapter, run_turn: Callable[[str | None], Awaitable[TurnResult[T]]]
) -> T:
    """Advance the turn and check obligations before returning a final response."""
    instruction = None
    while True:
        tools.guard.start_turn()
        result = await run_turn(instruction)
        instruction = None
        if result.final:
            instruction = tools.guard.turn_end_instruction(tools.names)
            if instruction is None:
                return result.output
