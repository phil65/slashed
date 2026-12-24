"""Event definitions for command system."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import inspect
from typing import TYPE_CHECKING, Any


if TYPE_CHECKING:
    from slashed.base import BaseCommand, CommandContext


# Event classes
@dataclass
class CommandRegisteredEvent:
    """Event emitted when a command is registered."""

    command: BaseCommand


@dataclass
class CommandUnregisteredEvent:
    """Event emitted when a command is unregistered."""

    name: str


@dataclass
class CommandExecutedEvent[TData]:
    """Event emitted when a command is executed."""

    command: str
    context: CommandContext[TData]
    success: bool
    result: Any | None = None
    error: Exception | None = None


@dataclass
class CommandOutputEvent[TData]:
    """Event emitted when a command is executed."""

    output: str
    context: CommandContext[TData]


CommandStoreEvent = (
    CommandRegisteredEvent
    | CommandUnregisteredEvent
    | CommandExecutedEvent[Any]
    | CommandOutputEvent[Any]
)


CommandStoreEventHandler = Callable[[CommandStoreEvent], Any | Awaitable[Any]]


async def handle_event(handler: CommandStoreEventHandler, event: CommandStoreEvent) -> None:
    """Call an event handler, which may be synchronous or not."""
    result = handler(event)
    if inspect.isawaitable(result):
        await result
