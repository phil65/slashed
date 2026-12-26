"""The completion dropdown of the Textual command widgets, and commands which take long."""

import asyncio
from typing import TYPE_CHECKING, Any

import pytest

from slashed import CallbackCompleter, ChoiceCompleter, Command, CommandContext
from slashed.completion import CompletionItem, CompletionProvider


if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from textual.pilot import Pilot

    from slashed import CompletionContext


pytest.importorskip("textual")

from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Input

from slashed.textual_adapter import CommandInput, CommandTextArea, SlashedApp


type _Widget = CommandInput[Any] | CommandTextArea[Any]


class _App(App[None]):
    """App with one command widget; `calls` lists what ran."""

    def __init__(
        self,
        widget: type[_Widget],
        completer: CompletionProvider | None = None,
        *,
        at_bottom: bool = False,
    ) -> None:
        super().__init__()
        self.widget = widget
        self.completer = completer
        self.at_bottom = at_bottom
        self.calls: list[tuple[str, ...]] = []

    def compose(self) -> ComposeResult:
        def run(ctx: CommandContext[Any], *args: str) -> None:
            self.calls.append(args)

        widget = self.widget(id="input", output_id="out")
        widget.store.register_command(Command(run, name="log", completer=self.completer))
        parts = [widget, VerticalScroll(id="out")]
        yield from reversed(parts) if self.at_bottom else parts

    def on_mount(self) -> None:
        self.input.focus()

    @property
    def input(self) -> _Widget:
        return self.query_one("#input")  # type: ignore[return-value]

    def type(self, text: str) -> None:
        """Insert a text at once."""
        if isinstance(self.input, CommandInput):
            self.input.insert_text_at_cursor(text)
        else:
            self.input.insert(text)


@pytest.fixture(params=[CommandInput, CommandTextArea])
def widget(request: pytest.FixtureRequest) -> type[_Widget]:
    return request.param


class _GatedCompleter(CompletionProvider):
    """Offers `<word>-1` and `<word>-2`, for words in `blocked` only after their event."""

    def __init__(self) -> None:
        self.blocked: dict[str, asyncio.Event] = {}

    async def get_completions(
        self, context: CompletionContext[Any]
    ) -> AsyncIterator[CompletionItem]:
        word = context.current_word
        if event := self.blocked.get(word):
            async with asyncio.timeout(5):  # Ends the test if the widget waits, too
                await event.wait()
        for number in (1, 2):
            yield CompletionItem(f"{word}-{number}")


async def _press(pilot: Pilot[None], *keys: str) -> None:
    for key in keys:
        await pilot.press(key)
        await pilot.pause()


@pytest.mark.parametrize("count", [2, 30])
@pytest.mark.parametrize("at_bottom", [False, True])
async def test_dropdown_is_next_to_the_line(widget: type[_Widget], count: int, *, at_bottom: bool):
    choices = ChoiceCompleter([f"choice{i}" for i in range(count)])
    app = _App(widget, choices, at_bottom=at_bottom)
    async with app.run_test(size=(60, 16)) as pilot:
        app.type("/log c")
        await pilot.pause()
        region = app.input._dropdown.region
        line = app.input.get_cursor_screen_position()[1]
        assert region.y >= 0
        assert region.bottom <= app.screen.size.height
        assert region.height == (4 if count == 2 else 10)  # noqa: PLR2004
        assert (region.bottom if at_bottom else region.y - 1) == line


async def test_dropdown_keeps_markup_in_choices_and_descriptions(widget: type[_Widget]):
    choice = "report[bold]1[/bold].txt"
    choices = ChoiceCompleter({choice: "[italic]Draft[/italic]\nSecond line"})
    app = _App(widget, choices)
    async with app.run_test() as pilot:
        app.type("/log rep")
        await pilot.pause()
        option = app.input._dropdown.get_option_at_index(0)
        assert str(option.prompt) == f"{choice} - [italic]Draft[/italic]"


async def test_dropdown_above_the_line_has_room_for_wrapped_options():
    long = "A description which takes more than one line in this terminal"
    app = _App(CommandInput, ChoiceCompleter({"a": long, "ab": long}), at_bottom=True)
    async with app.run_test(size=(40, 16)) as pilot:
        for char in ("/log ", "a"):  # Hidden before, then already open
            app.type(char)
            await pilot.pause()
            region = app.input._dropdown.region
            assert region.height == 6  # noqa: PLR2004
            assert region.bottom == app.input.get_cursor_screen_position()[1]


async def test_dropdown_height_can_be_set_with_css():
    class _Small(_App):
        CSS = "CommandDropdown { max-height: 5; }"

    app = _Small(CommandInput, ChoiceCompleter([f"c{i}" for i in range(20)]), at_bottom=True)
    async with app.run_test(size=(60, 16)) as pilot:
        app.type("/log c")
        await pilot.pause()
        assert app.input._dropdown.region.height == 5  # noqa: PLR2004


async def test_error_of_a_completer_hides_the_dropdown(widget: type[_Widget]):
    def complete(_context: CompletionContext[Any]) -> list[str]:
        return ["one"]

    class _Completer(CallbackCompleter):
        async def get_completions(
            self, context: CompletionContext[Any]
        ) -> AsyncIterator[CompletionItem]:
            if context.current_word:
                msg = "server is gone"
                raise ConnectionError(msg)
            async for item in super().get_completions(context):
                yield item

    app = _App(widget, _Completer(complete))
    async with app.run_test() as pilot:
        app.type("/log ")
        await pilot.pause()
        assert app.input._showing_dropdown
        await _press(pilot, "o")
        assert not app.input._showing_dropdown
        await _press(pilot, "enter")
        assert app.calls == [("o",)]


async def test_typing_goes_on_during_a_slow_completion(widget: type[_Widget]):
    completer = _GatedCompleter()
    app = _App(widget, completer)
    async with app.run_test() as pilot:
        app.type("/log a")
        await pilot.pause()
        await _press(pilot, "down")
        completer.blocked["ab"] = asyncio.Event()
        await _press(pilot, "b")
        assert app.input.get_first_line() == "/log ab"
        # The options are still those for `a`: not for this line
        await _press(pilot, "tab")
        assert app.input.get_first_line() == "/log ab"
        await _press(pilot, "enter")
        assert app.calls == [("ab",)]


async def test_a_new_key_replaces_the_completion_which_is_fetched(widget: type[_Widget]):
    completer = _GatedCompleter()
    completer.blocked["a"] = asyncio.Event()
    app = _App(widget, completer)
    async with app.run_test() as pilot:
        app.type("/log a")
        await pilot.pause()
        assert not app.input._showing_dropdown
        await _press(pilot, "b")
        completer.blocked["a"].set()
        await pilot.pause()
        await _press(pilot, "tab")
        assert app.input.get_first_line() == "/log ab-1"


async def test_escape_stops_a_completion_which_is_fetched(widget: type[_Widget]):
    completer = _GatedCompleter()
    completer.blocked["a"] = asyncio.Event()
    app = _App(widget, completer)
    async with app.run_test() as pilot:
        app.type("/log a")
        await pilot.pause()
        await _press(pilot, "escape")
        completer.blocked["a"].set()
        await pilot.pause()
        assert not app.input._showing_dropdown


async def test_widget_can_be_mounted_again(widget: type[_Widget]):
    app = _App(widget, ChoiceCompleter(["one"]))
    async with app.run_test() as pilot:
        for _ in range(2):
            await app.recompose()
            await pilot.pause()
        app.type("/log o")
        await pilot.pause()
        assert app.input._showing_dropdown
        assert len(app.query("CommandDropdown")) == 1
        # Without an id, the dropdowns of two widgets had the same one
        await app.mount(widget(output_id="out"), widget(output_id="out"))
        assert len(app.query("CommandDropdown")) == 3  # noqa: PLR2004


async def test_slashed_app_handles_keys_while_a_command_runs():
    class _Slashed(SlashedApp[None, None]):
        def __init__(self) -> None:
            super().__init__()
            self.answer = asyncio.Event()
            self.log_: list[str] = []
            self.store.register_command(Command(self.ask, name="ask"))

        def compose(self) -> ComposeResult:
            yield Input(id="command-input")

        async def ask(self) -> None:
            self.log_.append("asked")
            await self.wait_for_answer()
            self.log_.append("answered")

        async def wait_for_answer(self) -> None:
            async with asyncio.timeout(5):  # The key doesn't arrive if the app waits, too
                await self.answer.wait()

        @SlashedApp.command_input("command-input")
        async def handle_text(self, value: str) -> None:
            self.log_.append(value)
            await self.wait_for_answer()
            self.log_.append(f"{value} done")

        def key_f2(self) -> None:
            self.answer.set()

    for text, expected in (("/ask", ["asked", "answered"]), ("hello", ["hello", "hello done"])):
        app = _Slashed()
        async with app.run_test() as pilot:
            field = app.query_one(Input)
            field.focus()
            field.value = text
            await _press(pilot, "enter")
            assert field.value == ""
            assert app.log_ == expected[:1]
            await _press(pilot, "x", "f2")
            assert field.value == "x"
            assert app.log_ == expected
