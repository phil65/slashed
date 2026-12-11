"""Regression tests for the 2026-12 cleanup round."""

from typing import TYPE_CHECKING, Any

import pytest

from slashed import CommandContext, CommandStore, ShellExecutor
from slashed.base import Command, CommandResult


if TYPE_CHECKING:
    import pathlib

    from slashed.events import CommandExecutedEvent  # never imported at runtime


async def test_pipeline_keeps_stderr_of_every_stage():
    async def fail_first(ctx: CommandContext[Any]) -> CommandResult:
        return CommandResult(stdout="data", stderr="first warned\n")

    async def second(ctx: CommandContext[Any]) -> CommandResult:
        return CommandResult(stdout=ctx.stdin.upper(), stderr="second warned\n")

    store = CommandStore()
    store.register_command(Command(fail_first, name="first"))
    store.register_command(Command(second, name="second"))
    result = await ShellExecutor(store).execute("first | second", store.create_context(None))
    assert result.stdout == "DATA"
    assert result.stderr == "first warned\nsecond warned\n"


async def test_long_flag_with_equals_value():
    got: list[Any] = []

    async def count(ctx: CommandContext[Any], name: str = "", *, n: int = 0) -> None:
        got.append((name, n))

    store = CommandStore()
    store.register_command(Command(count, name="count"))
    ctx = store.create_context(None)
    await store.execute_command("count --n=3 foo", ctx)
    await ShellExecutor(store).execute("count --n=4 bar", ctx)
    await store.execute_command("count --name=a=b", ctx)
    assert got == [("foo", 3), ("bar", 4), ("a=b", 0)]


async def test_dashed_flag_maps_to_underscore_parameter():
    got: list[Any] = []

    async def deploy(ctx: CommandContext[Any], dry_run: bool = False) -> None:
        got.append(dry_run)

    store = CommandStore()
    store.register_command(Command(deploy, name="deploy"))
    ctx = store.create_context(None)
    await store.execute_command("deploy --dry-run true", ctx)
    await ShellExecutor(store).execute("deploy --dry-run yes", ctx)
    assert got == [True, True]


async def test_context_detected_by_annotation_with_unresolvable_sibling():
    got: list[Any] = []

    async def show(c: CommandContext[Any], event: CommandExecutedEvent | None = None) -> None:
        got.append(c)

    store = CommandStore()
    store.register_command(Command(show, name="show"))
    ctx = store.create_context(None)
    await store.execute_command("show", ctx)
    assert got == [ctx]


async def test_history_write_failure_does_not_fail_the_command(tmp_path: pathlib.Path):
    history = tmp_path / "history"
    store = CommandStore(history_file=history)
    history.mkdir()  # appending to a directory raises IsADirectoryError

    async def ok(ctx: CommandContext[Any]) -> str:
        return "done"

    store.register_command(Command(ok, name="ok"))
    assert await store.execute_command("ok", store.create_context(None)) == "done"
    assert store.get_history() == ["ok"]


async def test_command_input_handler_of_subclass_is_called():
    pytest.importorskip("textual")
    from textual.widgets import Input

    from slashed.textual_adapter import SlashedApp

    got: list[str] = []

    class EchoApp(SlashedApp[None, None]):
        def compose(self):
            yield Input(id="command-input")

        @SlashedApp.command_input("command-input")
        async def handle_text(self, value: str) -> None:
            got.append(value)

    app = EchoApp()
    async with app.run_test() as pilot:
        app.query_one(Input).focus()
        await pilot.press("h", "i", "enter")
        await pilot.pause()
    assert got == ["hi"]
