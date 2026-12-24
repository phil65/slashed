"""Output writers and the completion dropdown show text as it is, `Markup` is opt-in."""

import io
import logging
from typing import TYPE_CHECKING, Any

import pytest

from slashed import Command, CommandContext, CommandStore, DefaultOutputWriter, Markup
from slashed.completion import CompletionItem


if TYPE_CHECKING:
    from textual.app import App

    from slashed.textual_adapter import CommandInput


PLAIN = [
    "PATH [/usr/bin] ok",
    "x[0] arr[i] [bold]",
    "page [slug].tsx",
    "[@click=app.quit]text[/]",
    "a :bug: b",
]


async def _print(message: str, **kwargs: Any) -> str:
    file = io.StringIO()
    kwargs.setdefault("force_terminal", False)  # Whatever FORCE_COLOR says
    await DefaultOutputWriter(file=file, width=80, **kwargs).print(message)
    return file.getvalue()


@pytest.mark.parametrize("text", PLAIN)
async def test_default_writer_prints_text_as_is(text: str):
    pytest.importorskip("rich")
    assert await _print(text) == f"{text}\n"


async def test_default_writer_markup_is_opt_in():
    pytest.importorskip("rich")
    assert await _print(Markup("[bold]hi[/] :bug:")) == "hi 🐛\n"
    assert await _print("[bold]hi[/] :bug:", markup=True) == "hi 🐛\n"
    assert await _print("[bold]hi[/] :bug:", markup=True, emoji=False) == "hi :bug:\n"
    styled = await _print(
        Markup("[bold]hi[/]"), force_terminal=True, color_system="standard", no_color=False
    )
    assert "\x1b[1mhi" in styled


async def test_command_printing_brackets_succeeds():
    async def show(ctx: CommandContext[Any], text: str) -> None:
        await ctx.print(text)

    store = CommandStore(commands=[Command(show)])
    events: list[bool] = []
    store.command_executed.connect(lambda event: events.append(event.success))
    await store.execute_command_with_context("show 'PATH [/usr/bin] ok'")
    assert events == [True]


def _app() -> tuple[App[None], list[str]]:
    from textual.app import App, ComposeResult
    from textual.containers import VerticalScroll
    from textual.widgets import Label, Static

    from slashed.textual_adapter import CommandInput

    clicked: list[str] = []

    class _App(App[None]):
        def compose(self) -> ComposeResult:
            yield CommandInput(id="input", status_id="label")
            yield VerticalScroll(id="main-output")
            yield Label(id="label")
            yield Static(id="static")

        def action_note(self) -> None:
            clicked.append("note")

    return _App(), clicked


def _input(app: App[None]) -> CommandInput[Any]:
    from slashed.textual_adapter import CommandInput

    return app.query_one("#input", CommandInput)


@pytest.mark.parametrize("text", PLAIN)
async def test_textual_writer_shows_text_as_is(text: str):
    pytest.importorskip("textual")
    from textual.widgets import Static

    app, _ = _app()
    async with app.run_test() as pilot:
        writer = _input(app).output_writer
        writer.bind("static", "#static")
        for output_id in ("main", "status", "static"):
            await writer.print(text, output_id)
        await pilot.pause()
        for query in ("#main-output Label", "#label", "#static"):
            assert app.query_one(query, Static).visual.plain == text


async def test_textual_writer_shows_rich_renderables():
    pytest.importorskip("textual")
    from rich.table import Table
    from textual.widgets import Label

    app, _ = _app()
    async with app.run_test() as pilot:
        table: Any = Table("name")
        await _input(app).output_writer.print(table)
        await pilot.pause()
        assert app.query_one("#main-output Label", Label).content is table


async def test_textual_writer_error_for_unknown_command_name():
    pytest.importorskip("textual")
    from textual.widgets import Label

    app, _ = _app()
    async with app.run_test() as pilot:
        await _input(app)._execute_command("foo[/bar]")
        await pilot.pause()
        shown = app.query_one("#main-output Label", Label).visual.plain
        assert shown == "Error: Unknown command: foo[/bar]"


@pytest.mark.parametrize("markup", [False, True])
async def test_textual_writer_links_only_in_markup(markup: bool):
    pytest.importorskip("textual")
    text = "[@click=app.note]Click here[/]"
    app, clicked = _app()
    async with app.run_test() as pilot:
        await _input(app).output_writer.print(Markup(text) if markup else text)
        await pilot.pause()
        await pilot.click("#main-output Label", offset=(2, 0))
        await pilot.pause()
    assert clicked == (["note"] if markup else [])


async def test_log_notifications_show_text_as_is():
    pytest.importorskip("textual")
    from slashed.textual_adapter.log import UINotificationHandler

    app, _ = _app()
    async with app.run_test() as pilot:
        handler = UINotificationHandler(_input(app))
        record = {"levelno": logging.INFO, "msg": "completing [/usr/bin]"}
        handler.emit(logging.makeLogRecord(record))
        await pilot.pause()
        [notification] = app._notifications
        assert notification.message == "completing [/usr/bin]"
        assert not notification.markup


def test_dropdown_option_shows_text_as_is():
    pytest.importorskip("textual")
    from rich.text import Text

    from slashed.textual_adapter.dropdown import CompletionOption

    option = CompletionOption(CompletionItem("pages/[slug].tsx", metadata="Match [/path] [name]"))
    assert isinstance(option.prompt, Text)
    assert option.prompt.plain == "pages/[slug].tsx - Match [/path] [name]"
    assert [str(span.style) for span in option.prompt.spans] == ["blue", "green"]


async def test_dropdown_opens_with_brackets_in_descriptions():
    pytest.importorskip("textual")
    app, _ = _app()
    async with app.run_test() as pilot:
        widget = _input(app)
        widget.store.register_command(
            Command(lambda: None, name="route", description="Match [/path] patterns")
        )
        widget.focus()
        await pilot.press("slash", "r", "o")
        await pilot.pause()
        assert widget._dropdown.option_count == 1
