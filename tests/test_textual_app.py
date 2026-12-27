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


async def test_slashed_app_custom_command_input_id_and_ignores_other_inputs():
    seen: list[str] = []
    ran: list[str] = []

    def ping(word: str) -> None:
        ran.append(word)

    class _MultiInputApp(SlashedApp[None, None]):
        def compose(self) -> ComposeResult:
            yield Input(id="custom-input")
            yield Input(id="search")
            yield Input()

        @SlashedApp.command_input("custom-input")
        async def handle_custom(self, value: str) -> None:
            seen.append(value)

    app = _MultiInputApp(commands=[Command(ping)])
    async with app.run_test() as pilot:
        # Custom registered input executes slash commands and clears itself
        custom = app.query_one("#custom-input", Input)
        custom.focus()
        custom.value = "/ping ok"
        await pilot.press("enter")
        await pilot.pause()
        assert ran == ["ok"]
        assert custom.value == ""

        # Custom registered input routes plain text to its handler and clears itself
        custom.value = "hello"
        await pilot.press("enter")
        await pilot.pause()
        assert seen == ["hello"]
        assert custom.value == ""

        # Unregistered input is ignored (even with leading '/') and keeps its value
        search = app.query_one("#search", Input)
        search.focus()
        search.value = "/ping nope"
        await pilot.press("enter")
        await pilot.pause()
        assert ran == ["ok"]
        assert seen == ["hello"]
        assert search.value == "/ping nope"

        # Input without an id is also ignored without raising
        unnamed = next(w for w in app.query(Input) if w.id is None)
        unnamed.focus()
        unnamed.value = "/ping anon"
        await pilot.press("enter")
        await pilot.pause()
        assert ran == ["ok"]
        assert unnamed.value == "/ping anon"
