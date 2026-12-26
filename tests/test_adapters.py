"""Completion adapters (prompt_toolkit, Textual), the help command and built-in completers."""

from typing import TYPE_CHECKING, Any

import pytest

from slashed import CommandContext, CommandStore
from slashed.base import Command
from slashed.completers import ChoiceCompleter, PathCompleter
from slashed.completion import CompletionContext


if TYPE_CHECKING:
    import pathlib


pytest.importorskip("prompt_toolkit")

from prompt_toolkit.document import Document


def _store_with_color() -> CommandStore:
    async def color(ctx: CommandContext[Any], name: str) -> None:
        """Pick a color."""
        await ctx.print(f"color={name}")

    store = CommandStore()
    store.register_command(
        Command(color, name="color", completer=ChoiceCompleter({"red": "Red", "green": "Green"}))
    )
    store.register_builtin_commands()
    return store


async def _complete(store: CommandStore, text: str) -> list[tuple[str, int]]:
    from slashed.prompt_toolkit_completer import PromptToolkitCompleter

    completer = PromptToolkitCompleter(store)
    document = Document(text, cursor_position=len(text))
    return [
        (c.text, c.start_position)
        async for c in completer.get_completions_async(document, complete_event=None)
    ]


async def test_prompt_toolkit_completes_command_names():
    store = _store_with_color()
    assert await _complete(store, "/co") == [("color", -2)]
    assert await _complete(store, "no slash") == []


async def test_prompt_toolkit_completes_arguments():
    store = _store_with_color()
    assert await _complete(store, "/color g") == [("green", -1)]
    assert await _complete(store, "/color ") == [("red", 0), ("green", 0)]


async def test_help_lists_one_line_for_each_command():
    def deploy() -> None:
        """Deploy the app.

        Usage: /deploy
        """

    store = CommandStore(commands=[Command(deploy)])
    store.register_builtin_commands()
    out: list[str] = []
    ctx = store.create_context(None, output_writer=out.append)
    await store.execute_command("help", ctx)
    lines = [line.strip() for line in out[0].splitlines() if line.strip()]
    assert lines == [
        "## Available commands:",
        "General:",
        "/deploy           - *Deploy the app.*",
        "System:",
        "/help             - *Display help information about commands.*",
        "/exit             - *Exit the chat session.*",
    ]
    # Everything can still be searched, and is shown for one command
    await store.execute_command("help --search=usage", ctx)
    assert "/deploy" in out[1]
    await store.execute_command("help deploy", ctx)
    assert "Usage: /deploy" in out[2]


async def test_help_lists_and_details_commands():
    store = _store_with_color()
    out: list[str] = []
    ctx = store.create_context(None, output_writer=out.append)
    await store.execute_command("help", ctx)
    assert "/color" in out[-1]
    assert "/help" in out[-1]
    await store.execute_command("help color", ctx)
    assert "## Command: /color" in out[-1]
    assert "Pick a color." in out[-1]
    await store.execute_command("help --search=col", ctx)
    assert "/color" in out[-1]
    assert "/exit" not in out[-1]
    await store.execute_command("help --category nope", ctx)
    assert out[-1] == "No commands found in category 'nope'"
    await store.execute_command("help missing", ctx)
    assert out[-1] == "**Unknown command:** missing"


async def test_choice_completer_ignores_case_by_default():
    completer = ChoiceCompleter(["Alpha", "beta"])
    ctx = CompletionContext[Any](Document("al", 2))
    assert [i.text async for i in completer.get_completions(ctx)] == ["Alpha"]
    strict = ChoiceCompleter(["Alpha", "beta"], ignore_case=False)
    assert [i.text async for i in strict.get_completions(ctx)] == []


async def test_path_completer_filters_by_prefix_kind_and_pattern(tmp_path: pathlib.Path):
    (tmp_path / "data.csv").write_text("x")
    (tmp_path / "data.txt").write_text("x")
    (tmp_path / "docs").mkdir()
    (tmp_path / ".hidden").write_text("x")

    def names(items: list[Any]) -> set[str]:
        return {i.display for i in items}

    completer = PathCompleter(base_path=tmp_path)
    ctx = CompletionContext[Any](Document("d", 1))
    assert names([i async for i in completer.get_completions(ctx)]) == {
        "data.csv",
        "data.txt",
        "docs",
    }
    only_csv = PathCompleter(["*.csv"], directories=False, base_path=tmp_path)
    assert names([i async for i in only_csv.get_completions(ctx)]) == {"data.csv"}
    with_hidden = PathCompleter(base_path=tmp_path, show_hidden=True)
    ctx_all = CompletionContext[Any](Document("", 0))
    assert ".hidden" in names([i async for i in with_hidden.get_completions(ctx_all)])


async def test_command_input_dropdown_completes_and_executes():
    pytest.importorskip("textual")
    from textual.app import App, ComposeResult
    from textual.containers import VerticalScroll

    from slashed.textual_adapter import CommandInput

    class _App(App[None]):
        def compose(self) -> ComposeResult:
            yield CommandInput(output_id="main-output", enable_system_commands=False)
            yield VerticalScroll(id="main-output")

    app = _App()
    async with app.run_test() as pilot:
        widget = app.query_one(CommandInput)
        widget.focus()
        await pilot.press("/", "h", "e")
        await pilot.pause()
        assert widget._showing_dropdown
        assert widget._dropdown.option_count == 1
        await pilot.press("tab")
        await pilot.pause()
        assert widget.value == "/help"
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert widget.value == ""
        labels = app.query_one("#main-output").query("Label")
        assert any("Available commands" in str(label.render()) for label in labels)


@pytest.mark.parametrize("name", ["CommandInput", "CommandTextArea"])
async def test_command_widgets_enable_system_commands_on_request(name: str):
    pytest.importorskip("textual")
    from textual.app import App

    from slashed import textual_adapter

    widget_cls = getattr(textual_adapter, name)
    async with App[None]().run_test():
        assert {c.name for c in widget_cls().store.list_commands()} == {"help", "exit"}
        enabled = widget_cls(enable_system_commands=True)
        assert {"exec", "run", "env"} <= {c.name for c in enabled.store.list_commands()}
