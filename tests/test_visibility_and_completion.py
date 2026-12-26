"""Regression tests for visibility filtering (#32) and completion matching (#14)."""

from typing import TYPE_CHECKING, Any

import pytest

from slashed import (
    ChoiceCompleter,
    Command,
    CommandRouter,
    CommandStore,
    PathCompleter,
)
from slashed.completion import CommandCompleter, CompletionContext


if TYPE_CHECKING:
    import pathlib


pytest.importorskip("prompt_toolkit")

from prompt_toolkit.document import Document


async def test_help_and_completers_respect_visible_predicate():
    from slashed.prompt_toolkit_completer import PromptToolkitCompleter

    store = CommandStore()
    await store.initialize()
    store.register_command(
        Command(lambda: None, name="secret", description="hidden", visible=lambda ctx: False)
    )
    store.register_command(
        Command(
            lambda: None,
            name="admin",
            description="admin only",
            visible=lambda ctx: ctx.data == "admin",
        )
    )

    # /help listing respects visibility
    out: list[str] = []
    user_ctx = store.create_context("user", output_writer=out.append)
    await store.execute_command("help", user_ctx)
    assert "/secret" not in out[-1]
    assert "/admin" not in out[-1]
    assert "/help" in out[-1]

    admin_ctx = store.create_context("admin", output_writer=out.append)
    await store.execute_command("help", admin_ctx)
    assert "/secret" not in out[-1]
    assert "/admin" in out[-1]

    # HelpCommand.get_completer respects visibility and filters by prefix
    help_cmd = store.get_command("help")
    assert help_cmd is not None
    help_completer = help_cmd.get_completer()
    assert help_completer is not None
    user_help_items = [
        item.text
        async for item in help_completer.get_completions(
            CompletionContext(Document("/help "), user_ctx)
        )
    ]
    assert "secret" not in user_help_items
    assert "admin" not in user_help_items
    assert "help" in user_help_items

    admin_help_items = [
        item.text
        async for item in help_completer.get_completions(
            CompletionContext(Document("/help ad"), admin_ctx)
        )
    ]
    assert admin_help_items == ["admin"]

    # PromptToolkitCompleter respects visibility for command names and /help args
    ptk_user = PromptToolkitCompleter(store=store, data="user")
    user_names = [
        c.text async for c in ptk_user.get_completions_async(Document("/"), complete_event=None)
    ]
    assert "secret" not in user_names
    assert "admin" not in user_names
    assert "help" in user_names

    ptk_admin = PromptToolkitCompleter(store=store, data="admin")
    admin_names = [
        c.text async for c in ptk_admin.get_completions_async(Document("/ad"), complete_event=None)
    ]
    assert admin_names == ["admin"]

    # CommandCompleter respects visibility when command_context is present
    cmd_completer = CommandCompleter(store._commands)
    comp_user = [
        item.text
        async for item in cmd_completer.get_completions(CompletionContext(Document("/"), user_ctx))
    ]
    assert "secret" not in comp_user
    assert "admin" not in comp_user

    # CommandRouter respects visibility using the target route/global context
    router: CommandRouter[str, str] = CommandRouter("user", store)
    router.add_route("ops", "admin")
    router_global = [
        item.text
        async for item in router.get_completions(CompletionContext(Document(""), user_ctx))
    ]
    assert "secret" not in router_global
    assert "admin" not in router_global

    router_ops = [
        item.text
        async for item in router.get_completions(CompletionContext(Document("@ops "), user_ctx))
    ]
    assert "secret" not in router_ops
    assert "admin" in router_ops


async def test_textual_widgets_and_suggester_respect_visible_predicate():
    pytest.importorskip("textual")
    from textual.app import App, ComposeResult
    from textual.containers import VerticalScroll

    from slashed.textual_adapter import CommandInput, CommandTextArea, SlashedSuggester

    store = CommandStore()
    await store.initialize()
    store.register_command(
        Command(lambda: None, name="secret", description="hidden", visible=lambda ctx: False)
    )
    store.register_command(
        Command(
            lambda: None,
            name="admin",
            description="admin only",
            visible=lambda ctx: ctx.data == "admin",
        )
    )

    suggester = SlashedSuggester(store=store, context=store.create_context("user"))
    assert await suggester.get_suggestion("/sec") is None
    assert await suggester.get_suggestion("/adm") is None
    assert await suggester.get_suggestion("/he") == "/help"

    admin_suggester = SlashedSuggester(store=store, context=store.create_context("admin"))
    assert await admin_suggester.get_suggestion("/adm") == "/admin"

    for widget_cls in (CommandInput, CommandTextArea):

        class _App(App[None]):
            def __init__(self, cls: type[CommandInput[Any] | CommandTextArea[Any]]) -> None:
                super().__init__()
                self._cls = cls

            def compose(self) -> ComposeResult:
                widget = self._cls(id="input", output_id="out", context_data="user")
                widget.store.register_command(
                    Command(
                        lambda: None, name="secret", description="hidden", visible=lambda ctx: False
                    )
                )
                widget.store.register_command(
                    Command(
                        lambda: None,
                        name="admin",
                        description="admin only",
                        visible=lambda ctx: ctx.data == "admin",
                    )
                )
                yield widget
                yield VerticalScroll(id="out")

        app = _App(widget_cls)
        async with app.run_test() as pilot:
            widget = app.query_one("#input")
            assert isinstance(widget, (CommandInput, CommandTextArea))
            widget.focus()
            await pilot.press("/", "s", "e")
            await pilot.pause()
            assert not widget._showing_dropdown

            widget.clear_input()
            await pilot.pause()
            await pilot.press("/", "h", "e", "l", "p", "space", "s", "e", "c")
            await pilot.pause()
            assert not widget._showing_dropdown


async def test_prompt_toolkit_completer_preserves_provider_matches(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
):
    from slashed.prompt_toolkit_completer import PromptToolkitCompleter

    monkeypatch.chdir(tmp_path)
    (tmp_path / "README.md").write_text("hi")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("pass")

    store = CommandStore()
    store.register_command(Command(lambda x: None, name="open", completer=PathCompleter()))
    store.register_command(
        Command(lambda x: None, name="pick", completer=ChoiceCompleter(["Red", "Green"]))
    )
    ptk = PromptToolkitCompleter(store=store)

    open_items = [
        (c.text, c.start_position)
        async for c in ptk.get_completions_async(Document("/open READ"), complete_event=None)
    ]
    assert open_items == [("README.md", -4)]

    nested_items = [
        (c.text, c.start_position)
        async for c in ptk.get_completions_async(Document("/open src/ma"), complete_event=None)
    ]
    assert nested_items == [("src/main.py", -6)]

    pick_items = [
        (c.text, c.start_position)
        async for c in ptk.get_completions_async(Document("/pick r"), complete_event=None)
    ]
    assert pick_items == [("Red", -1)]


async def test_suggester_and_path_completer_preserve_relative_and_tilde_paths(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
):
    pytest.importorskip("textual")
    from slashed.textual_adapter import SlashedSuggester

    monkeypatch.chdir(tmp_path)
    (tmp_path / "README.md").write_text("hi")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("pass")

    home = tmp_path / "fake_home"
    home.mkdir()
    (home / "notes.txt").write_text("hi")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    store = CommandStore()
    store.register_command(Command(lambda x: None, name="open", completer=PathCompleter()))
    suggester = SlashedSuggester(store=store, context=store.create_context(None))

    assert await suggester.get_suggestion("/open READ") == "/open README.md"
    assert await suggester.get_suggestion("/open src/ma") == "/open src/main.py"
    assert await suggester.get_suggestion("/open ./READ") == "/open ./README.md"
    assert await suggester.get_suggestion("/open ~/not") == "/open ~/notes.txt"


@pytest.mark.parametrize(
    ("before", "after", "lines"),
    [
        ("/gr", "", ["/greet", "/group"]),
        ("  /gr", "", ["  /greet", "  /group"]),
        # The cursor is inside of the name: the rest of it isn't repeated
        ("/gre", "et", ["/greet"]),
        ("/gr", "t", ["/greet", "/groupt"]),
        ("/", "greet x", ["/greet x", "/groupgreet x"]),
        ("/gr", "eet Red", ["/greet Red", "/groupeet Red"]),
        ("/greet ", "Red", ["/greet GreenRed", "/greet RedRed"]),
        ("", "/greet", []),
        ("/nope ", "", []),
    ],
)
async def test_prompt_toolkit_completes_at_the_cursor(
    before: str, after: str, lines: list[str]
) -> None:
    from slashed.prompt_toolkit_completer import PromptToolkitCompleter

    store = CommandStore()
    colors = ChoiceCompleter(["Red", "Green"])
    store.register_command(Command(lambda x: None, name="greet", completer=colors))
    store.register_command(Command(lambda x: None, name="group"))
    document = Document(before + after, len(before))
    completions = PromptToolkitCompleter(store).get_completions_async(document, None)
    result = []
    async for item in completions:
        kept = before[: len(before) + item.start_position]
        assert -item.start_position <= len(before)
        result.append(kept + item.text + after)
    assert sorted(result) == lines
