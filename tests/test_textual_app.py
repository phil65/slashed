"""Tests for SlashedApp error/exit handling and completion dropdown closing."""

from typing import Any

import pytest

from slashed import ChoiceCompleter, Command


pytest.importorskip("textual")

from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Input, Label

from slashed.textual_adapter import CommandInput, CommandTextArea, SlashedApp


async def test_slashed_app_prints_errors_and_handles_exit():
    def broken() -> None:
        msg = "disk full"
        raise RuntimeError(msg)

    class _Demo(SlashedApp[None, None]):
        def compose(self) -> ComposeResult:
            yield Input(id="command-input")
            yield VerticalScroll(id="out")
            self.bind_output("main", "#out", default=True)

    # Unknown command prints an error
    app = _Demo(commands=[Command(broken)])
    async with app.run_test() as pilot:
        inp = app.query_one("#command-input", Input)
        inp.focus()
        inp.value = "/gret Bob"
        await pilot.press("enter")
        await pilot.pause()
        labels = [str(label.render()) for label in app.query("#out Label").results(Label)]
        assert len(labels) == 1
        assert "Unknown command: gret" in labels[0]
        assert app.is_running

    # Raising command prints an error
    app = _Demo(commands=[Command(broken)])
    async with app.run_test() as pilot:
        inp = app.query_one("#command-input", Input)
        inp.focus()
        inp.value = "/broken"
        await pilot.press("enter")
        await pilot.pause()
        labels = [str(label.render()) for label in app.query("#out Label").results(Label)]
        assert len(labels) == 1
        assert "disk full" in labels[0]
        assert app.is_running

    # /exit exits the app
    app = _Demo(commands=[Command(broken)])
    async with app.run_test() as pilot:
        inp = app.query_one("#command-input", Input)
        inp.focus()
        inp.value = "/exit"
        await pilot.press("enter")
        await pilot.pause()
        assert not app.is_running


async def test_slashed_app_error_without_default_output_does_not_crash():
    class _NoOutputApp(SlashedApp[None, None]):
        def compose(self) -> ComposeResult:
            yield Input(id="command-input")

    app = _NoOutputApp()
    async with app.run_test() as pilot:
        inp = app.query_one("#command-input", Input)
        inp.focus()
        inp.value = "/missing"
        await pilot.press("enter")
        await pilot.pause()
        assert app.is_running


@pytest.mark.parametrize("widget_cls", [CommandInput, CommandTextArea])
async def test_dropdown_stays_closed_after_accepting_completion(
    widget_cls: type[CommandInput[Any] | CommandTextArea[Any]],
):
    class _App(App[None]):
        def compose(self) -> ComposeResult:
            widget = widget_cls(id="input", output_id="out")
            widget.store.register_command(
                Command(
                    lambda ctx, level: None,
                    name="log",
                    completer=ChoiceCompleter(["info", "warn"]),
                )
            )
            yield widget
            yield VerticalScroll(id="out")

    app = _App()
    async with app.run_test() as pilot:
        widget = app.query_one("#input")
        assert isinstance(widget, (CommandInput, CommandTextArea))
        widget.focus()
        await pilot.press("/", "h", "e")
        await pilot.pause()
        assert widget._showing_dropdown
        # Accept command name completion with Tab: dropdown must stay closed
        await pilot.press("tab")
        await pilot.pause()
        assert widget.get_first_line() == "/help"
        assert not widget._showing_dropdown

        # Typing a space after accepting should still open completions again
        await pilot.press("space")
        await pilot.pause()
        assert widget._showing_dropdown

        # Accepting an already-exact match must also keep dropdown closed and not swallow next key
        widget.clear_input()
        await pilot.pause()
        await pilot.press("/", "l", "o", "g", "space", "i", "n", "f", "o")
        await pilot.pause()
        assert widget._showing_dropdown
        await pilot.press("tab")
        await pilot.pause()
        assert widget.get_first_line() == "/log info"
        assert not widget._showing_dropdown

        # Subsequent edit must trigger completions normally
        await pilot.press("backspace")
        await pilot.pause()
        assert widget.get_first_line() == "/log inf"
        assert widget._showing_dropdown
