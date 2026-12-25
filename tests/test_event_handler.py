"""The `event_handler` of a store and observers which fail."""

from typing import TYPE_CHECKING, Any

import pytest

from slashed import (
    Command,
    CommandContext,
    CommandError,
    CommandExecutedEvent,
    CommandOutputEvent,
    CommandStore,
)


if TYPE_CHECKING:
    from slashed.events import CommandStoreEvent, CommandStoreEventHandler


async def _greet(ctx: CommandContext[Any], name: str) -> str:
    if name == "bad":
        msg = "bad name"
        raise ValueError(msg)
    await ctx.print(f"hi {name}")
    return name


def _store(event_handler: CommandStoreEventHandler | None = None) -> CommandStore:
    return CommandStore(event_handler=event_handler, commands=[Command(_greet, name="greet")])


@pytest.mark.parametrize("is_async", [False, True])
async def test_event_handler_may_be_sync_or_async(is_async: bool):
    events: list[CommandStoreEvent] = []

    async def handle(event: CommandStoreEvent) -> None:
        events.append(event)

    store = _store(handle if is_async else events.append)
    printed: list[str] = []
    ctx = store.create_context(None, output_writer=printed.append)
    assert await store.execute_command("greet Ann", ctx) == "Ann"
    assert printed == ["hi Ann"]
    with pytest.raises(CommandError, match="bad name"):
        await store.execute_command("greet bad", ctx)
    output, success, failure = events
    assert isinstance(output, CommandOutputEvent)
    assert isinstance(success, CommandExecutedEvent)
    assert (success.success, success.result) == (True, "Ann")
    assert isinstance(failure, CommandExecutedEvent)
    assert (failure.success, str(failure.error)) == (False, "bad name")


@pytest.mark.parametrize("line", ["greet --help", "greet Ann"])
@pytest.mark.parametrize("use_signal", [False, True])
async def test_observer_error_is_no_command_failure(use_signal: bool, line: str):
    outcomes: list[bool] = []

    def observe(event: CommandStoreEvent) -> None:
        if not isinstance(event, CommandExecutedEvent):
            return
        outcomes.append(event.success)
        msg = "broken observer"
        raise LookupError(msg)

    store = _store(None if use_signal else observe)
    if use_signal:
        store.command_executed.connect(observe)
    ctx = store.create_context(None, output_writer=lambda _text: None)
    with pytest.raises(LookupError, match="broken observer"):
        await store.execute_command(line, ctx)
    assert outcomes == [True]


async def test_help_sends_the_events_of_a_command():
    events: list[CommandStoreEvent] = []
    store = _store(events.append)
    ctx = store.create_context(None, output_writer=lambda _text: None)
    assert await store.execute_command("greet --help", ctx) is None
    output, executed = events
    assert isinstance(output, CommandOutputEvent)
    assert isinstance(executed, CommandExecutedEvent)
    assert (executed.command, executed.success) == ("greet --help", True)
