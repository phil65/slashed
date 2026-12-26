"""Where the output of commands goes in Textual apps."""

from typing import Any

import pytest


pytest.importorskip("textual")

from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Input, Label

from slashed import Command, CommandContext
from slashed.textual_adapter import CommandInput, CommandTextArea, SlashedApp


WIDGETS = pytest.mark.parametrize("widget_cls", [CommandInput, CommandTextArea])


async def hello(ctx: CommandContext[Any]) -> None:
    await ctx.print("one")
    await ctx.print("two")


class Chat(Screen[None]):
    """A screen with a command widget, and its output if ``output``."""

    def __init__(self, widget_cls: type, *, output: bool = True) -> None:
        super().__init__()
        self.widget_cls = widget_cls
        self.output = output

    def compose(self) -> ComposeResult:
        widget = self.widget_cls(output_id="out", id="cmd")
        widget.store.register_command(Command(hello))
        yield widget
        if self.output:
            yield VerticalScroll(id="out")


async def run(pilot: Any, command: str) -> None:
    widget = pilot.app.screen.query_one("#cmd")
    widget.focus()
    if isinstance(widget, CommandInput):
        widget.value = command
    else:
        widget.text = command
    await pilot.press("escape", "enter")
    await pilot.pause()


def printed(screen: Screen[Any]) -> list[str]:
    return [str(label.render()) for label in screen.query("#out Label").results(Label)]


@WIDGETS
async def test_output_on_a_pushed_screen(widget_cls: type) -> None:
    class _App(App[None]):
        def compose(self) -> ComposeResult:
            yield VerticalScroll(id="out")  # of the default screen

    app = _App()
    async with app.run_test() as pilot:
        await app.push_screen(Chat(widget_cls))
        await run(pilot, "/hello")
        await run(pilot, "/nope")
        assert printed(app.screen) == ["one", "two", "Error: Unknown command: nope"]
        assert printed(app.screen_stack[0]) == []


@WIDGETS
async def test_output_on_another_screen(widget_cls: type) -> None:
    class _App(App[None]):
        def compose(self) -> ComposeResult:
            yield VerticalScroll(id="out")

    app = _App()
    async with app.run_test() as pilot:
        await app.push_screen(Chat(widget_cls, output=False))
        await run(pilot, "/hello")
        assert printed(app.screen_stack[0]) == ["one", "two"]


@WIDGETS
async def test_errors_without_a_place_for_output_are_notifications(widget_cls: type) -> None:
    app = App[None]()
    async with app.run_test() as pilot:
        await app.push_screen(Chat(widget_cls, output=False))
        await run(pilot, "/nope [x]")
        assert [n.message for n in app._notifications] == ["Error: Unknown command: nope"]


async def test_output_of_the_app_on_a_pushed_screen() -> None:
    class _Output(Screen[None]):
        def compose(self) -> ComposeResult:
            yield VerticalScroll(id="out")

    class _App(SlashedApp[None, None]):
        def compose(self) -> ComposeResult:
            yield Input(id="command-input")

        def on_mount(self) -> None:
            self.bind_output("main", "#out", default=True)

    app = _App()
    async with app.run_test():
        await app.push_screen(_Output())
        await app.context.print("hello")
        assert printed(app.screen) == ["hello"]
