"""Enter and Tab with the completion dropdown of the Textual command widgets open."""

from typing import TYPE_CHECKING, Any

import pytest

from slashed import (
    CallbackCompleter,
    ChoiceCompleter,
    Command,
    CommandContext,
    KeywordCompleter,
    PathCompleter,
)


if TYPE_CHECKING:
    import pathlib

    from textual.pilot import Pilot

    from slashed import CompletionContext, CompletionProvider
    from slashed.textual_adapter import CommandInput, CommandTextArea


pytest.importorskip("textual")

from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Label, TextArea


class _App(App[None]):
    """App with one command widget; `calls` lists what ran."""

    def __init__(self, widget: str, commands: dict[str, CompletionProvider | None]) -> None:
        super().__init__()
        self.widget = widget
        self.commands = commands
        self.calls: list[tuple[str, ...]] = []

    def compose(self) -> ComposeResult:
        from slashed import textual_adapter

        yield getattr(textual_adapter, self.widget)(id="input")
        yield VerticalScroll(id="main-output")

    def on_mount(self) -> None:
        for name, completer in self.commands.items():

            def run(ctx: CommandContext[Any], *args: str, _name: str = name) -> None:
                self.calls.append((_name, *args))

            self.input.store.register_command(Command(run, name=name, completer=completer))
        self.input.focus()

    @property
    def input(self) -> CommandInput[Any] | CommandTextArea[Any]:
        return self.query_one("#input")  # type: ignore[return-value]

    @property
    def text(self) -> str:
        return self.input.get_first_line()


async def _type(pilot: Pilot[None], text: str) -> None:
    """Type a text; all but its last key at once, which is much faster."""
    from textual.widgets import Input

    widget = pilot.app.query_one("#input")
    if isinstance(widget, Input):
        widget.insert_text_at_cursor(text[:-1])
    else:
        widget.insert(text[:-1])
    await pilot.press(text[-1])
    await pilot.pause()


async def _press(pilot: Pilot[None], *keys: str) -> None:
    for key in keys:
        await pilot.press(key)
        await pilot.pause()


@pytest.fixture(params=["CommandInput", "CommandTextArea"])
def widget(request: pytest.FixtureRequest) -> str:
    return request.param


async def test_enter_runs_the_typed_command(widget: str):
    app = _App(widget, {"deploy-all": None, "deploy": None})
    async with app.run_test() as pilot:
        await _type(pilot, "/deploy")
        assert app.input._showing_dropdown
        await _press(pilot, "enter")
        assert app.calls == [("deploy",)]
        assert app.text == ""


async def test_enter_runs_the_typed_argument(widget: str, tmp_path: pathlib.Path):
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "a.o").write_text("")
    commands: dict[str, CompletionProvider | None] = {
        "log": ChoiceCompleter(["info-verbose", "info"]),
        "deploy": ChoiceCompleter(["prod"]),
        "rm": PathCompleter(base_path=tmp_path),
    }
    app = _App(widget, commands)
    async with app.run_test() as pilot:
        for line in ("log info", "deploy prod", "rm build"):
            await _type(pilot, f"/{line}")
            assert app.input._showing_dropdown
            await _press(pilot, "enter")
        assert app.calls == [("log", "info"), ("deploy", "prod"), ("rm", "build")]


async def test_enter_completes_an_unambiguous_command_name(widget: str):
    app = _App(widget, {"status": None})
    async with app.run_test() as pilot:
        await _type(pilot, "/sta")
        await _press(pilot, "enter")
        assert app.calls == [("status",)]


async def test_enter_accepts_a_selected_completion():
    commands = {"log": ChoiceCompleter(["info", "info-verbose"])}
    app = _App("CommandInput", commands)
    async with app.run_test() as pilot:
        await _type(pilot, "/log in")
        await _press(pilot, "down", "enter")
        assert app.calls == [("log", "info-verbose")]
    # The text area inserts it, the next Enter runs the command
    app = _App("CommandTextArea", commands)
    async with app.run_test() as pilot:
        await _type(pilot, "/log in")
        await _press(pilot, "down", "enter")
        assert app.text == "/log info-verbose"
        assert app.calls == []
        await _press(pilot, "enter")
        assert app.calls == [("log", "info-verbose")]


async def test_typing_resets_the_selection(widget: str):
    app = _App(widget, {"log": ChoiceCompleter(["info", "info-verbose"])})
    async with app.run_test() as pilot:
        await _type(pilot, "/log inf")
        await _press(pilot, "down")
        await _type(pilot, "o")
        await _press(pilot, "enter")
        assert app.calls == [("log", "info")]


async def test_tab_after_a_space_adds_an_argument(widget: str):
    app = _App(widget, {"copy-env": ChoiceCompleter(["production", "staging"])})
    async with app.run_test() as pilot:
        await _type(pilot, "/copy-env prod ")
        await _press(pilot, "tab")
        assert app.text == "/copy-env prod production"


async def test_tab_keeps_the_rest_of_the_line(widget: str):
    app = _App(widget, {"copy-env": ChoiceCompleter(["production", "staging"])})
    async with app.run_test() as pilot:
        await _type(pilot, '/copy-env "a  b" sta')
        await _press(pilot, "tab")
        assert app.text == '/copy-env "a  b" staging'


async def test_tab_inserts_one_argument(widget: str, tmp_path: pathlib.Path):
    (tmp_path / "My Dir").mkdir()
    (tmp_path / "My Dir" / "a b.md").write_text("")
    path = PathCompleter(base_path=tmp_path)
    app = _App(widget, {"open": path, "set": ChoiceCompleter(["low", "high"])})
    async with app.run_test() as pilot:
        await _type(pilot, "/open My")
        await _press(pilot, "tab")
        await _type(pilot, "a")  # Inside of the directory, after the closing quote
        await _press(pilot, "tab", "enter")
        assert app.calls == [("open", str(path.base_path / "My Dir" / "a b.md"))]
        await _type(pilot, "/set --level=lo")
        await _press(pilot, "tab")
        assert app.text == "/set --level=low"


async def test_completers_see_the_whole_line(widget: str):
    def complete(context: CompletionContext[Any]) -> list[str]:
        return [f"{context.command_name}-{context.arg_position}-{context.command_args[0]}"]

    app = _App(
        widget,
        {
            "copy": CallbackCompleter(complete),
            "set": KeywordCompleter({"level": "Level"}, ChoiceCompleter(["low", "high"])),
        },
    )
    async with app.run_test() as pilot:
        await _type(pilot, "/copy prod ")
        await _press(pilot, "tab", "enter")
        await _type(pilot, "/set --level lo")
        await _press(pilot, "tab")
        assert app.calls == [("copy", "prod", "copy-1-prod")]
        assert app.text == "/set --level low"


async def test_completion_with_the_cursor_inside_the_line():
    app = _App("CommandInput", {"copy": ChoiceCompleter(["prod", "staging"])})
    async with app.run_test() as pilot:
        await _type(pilot, "/copy prod sta")
        await _press(pilot, *["left"] * 4, "u", "tab")
        assert app.text == "/copy produ staging"


CODE = "def f():\n    pass\n"


@pytest.mark.parametrize("dropdown", [False, True])
@pytest.mark.parametrize(
    ("text", "call", "rest"),
    [
        (f"/ask Explain this:\n{CODE}", ("Explain", "this:"), CODE),
        ("/ask this:\n\n  indented\n\n", ("this:",), "\n  indented\n\n"),
        ("/ask this:\n", ("this:",), ""),
        ("/ask this:\r\na\r\n  b", ("this:",), "a\r\n  b"),
        # A double quote takes the lines up to its end, an apostrophe doesn't
        (f'/ask "Explain:\n  it\'s x" this:\n{CODE}', ("Explain:\n  it's x", "this:"), CODE),
        ('/ask "a \\"b\nc" this:\nd"', ('a "b\nc', "this:"), 'd"'),
        ("/ask don't this:\nit's code", ("don't", "this:"), "it's code"),
    ],
)
async def test_enter_keeps_the_lines_after_the_command(
    text: str, call: tuple[str, ...], rest: str, *, dropdown: bool
):
    app = _App("CommandTextArea", {"ask": None})
    async with app.run_test() as pilot:
        area = app.query_one("#input", TextArea)
        area.load_text(text)
        await pilot.pause()
        if dropdown:  # Open, without a choice of the user
            app.input._showing_dropdown = True
        await _press(pilot, "enter")
        assert app.calls == [("ask", *call)]
        assert area.text == rest


@pytest.mark.parametrize("dropdown", [False, True])
@pytest.mark.parametrize("text", [f'/ask "Explain this:\n{CODE}', "/ask C:\\\nnext", '/ask "one'])
async def test_enter_keeps_a_command_that_cannot_be_split(text: str, *, dropdown: bool):
    app = _App("CommandTextArea", {"ask": None})
    async with app.run_test() as pilot:
        area = app.query_one("#input", TextArea)
        area.load_text(text)
        await pilot.pause()
        if dropdown:
            app.input._showing_dropdown = True
        await _press(pilot, "enter")
        assert app.calls == []
        assert area.text == text
        (output,) = app.query("#main-output Label").results(Label)
        assert "Invalid command syntax" in str(output.render())
