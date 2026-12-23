"""Signals and the command events of a store."""

from typing import Any

import pytest

from slashed import Command, CommandStore
from slashed.signals import Signal


def _command(name: str) -> Command:
    async def run() -> None: ...

    return Command(name=name, description=name, execute_func=run)


def test_callbacks_run_in_order_until_disconnected() -> None:
    signal = Signal[int]()
    calls: list[tuple[str, int]] = []

    @signal.connect
    def first(value: int) -> None:
        calls.append(("first", value))
        signal.disconnect(first)  # while emitting: the next callback still runs

    @signal.connect
    def second(value: int) -> None:
        calls.append(("second", value))

    signal.emit(1)
    signal.emit(2)
    assert calls == [("first", 1), ("second", 1), ("second", 2)]
    signal.disconnect(first)  # not connected any more: no error


def test_bound_methods_can_be_disconnected() -> None:
    signal = Signal[int]()
    values: list[int] = []
    signal.connect(values.append)
    signal.disconnect(values.append)  # another bound method object, but equal
    signal.emit(1)
    assert values == []


def test_callback_errors_reach_the_emitter() -> None:
    signal = Signal[str]()
    signal.connect(int)
    with pytest.raises(ValueError, match="invalid literal"):
        signal.emit("x")


def test_command_events() -> None:
    store = CommandStore()
    other = CommandStore()
    events: list[tuple[Any, ...]] = []
    store.command_events.added.connect(lambda *args: events.append(("added", *args)))
    store.command_events.removed.connect(lambda *args: events.append(("removed", *args)))
    store.command_events.changed.connect(lambda *args: events.append(("changed", *args)))
    a, new_a, b = _command("a"), _command("a"), _command("b")

    other.register_command(a)  # signals belong to one store
    assert events == []

    store.register_command(a)
    store.register_command(a, replace=True)  # the same command: no change
    store.register_command(new_a, replace=True)
    store.register_command(b)
    store.unregister_command("a")
    store.unregister_command("a")
    store.clear()
    assert events == [
        ("added", "a", a),
        ("changed", "a", a, new_a),
        ("added", "b", b),
        ("removed", "a", new_a),
        ("removed", "b", b),
    ]
    assert store.list_commands() == []
