"""Synchronous signals: lists of callbacks, called in the order they were connected."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any


if TYPE_CHECKING:
    from collections.abc import Callable

    from slashed.base import BaseCommand


class Signal[*Ts]:
    """A list of callbacks that `emit` calls one after another.

    Callbacks are held strongly: disconnect those that should not outlive their owner.
    An exception in a callback goes to the caller of `emit`.
    """

    __slots__ = ("_callbacks",)

    def __init__(self) -> None:
        self._callbacks: list[Callable[[*Ts], Any]] = []

    def connect[F: Callable[..., Any]](self, callback: F) -> F:
        """Call `callback` on every emit. Can be used as a decorator."""
        self._callbacks.append(callback)
        return callback

    def disconnect(self, callback: Callable[[*Ts], Any]) -> None:
        """Stop calling `callback`; does nothing if it is not connected."""
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def emit(self, *args: *Ts) -> None:
        """Call all callbacks with `args`."""
        for callback in tuple(self._callbacks):  # callbacks may connect or disconnect
            callback(*args)


@dataclass(frozen=True, slots=True)
class CommandEvents:
    """Signals for changes to the commands of a store, each emitted after the change."""

    added: Signal[str, BaseCommand] = field(default_factory=Signal)
    """`(name, command)`: a command was registered."""

    removed: Signal[str, BaseCommand] = field(default_factory=Signal)
    """`(name, command)`: a command was unregistered."""

    changed: Signal[str, BaseCommand, BaseCommand] = field(default_factory=Signal)
    """`(name, old_command, new_command)`: a command was replaced."""
