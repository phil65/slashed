"""Suggestions of the Textual `SlashedSuggester`."""

from typing import TYPE_CHECKING

import pytest

from slashed import CallbackCompleter, ChoiceCompleter, Command, CommandStore


if TYPE_CHECKING:
    from textual.suggester import SuggestionReady

    from slashed.completion import CompletionProvider
    from slashed.textual_adapter import SlashedSuggester


pytest.importorskip("textual")


def _suggester(
    completer: CompletionProvider | None = None, *, case_sensitive: bool = False
) -> SlashedSuggester:
    from slashed.textual_adapter import SlashedSuggester

    store = CommandStore(commands=[Command(lambda: None, name="greet", completer=completer)])
    return SlashedSuggester(store, store.create_context(None), case_sensitive=case_sensitive)


async def _suggest(suggester: SlashedSuggester, value: str) -> str | None:
    """The suggestion for a value as Textual's Input requests it."""
    from textual.dom import DOMNode

    ready: list[str] = []

    class _Requester(DOMNode):
        def post_message(self, message: SuggestionReady) -> bool:
            ready.append(message.suggestion)
            return True

    await suggester._get_suggestion(_Requester(), value)
    return ready[0] if ready else None


async def test_suggests_choices_with_capitals():
    suggester = _suggester(ChoiceCompleter(["World", "Team"]))
    assert await _suggest(suggester, "/greet ") == "/greet World"
    assert await _suggest(suggester, "/greet W") == "/greet World"
    assert await _suggest(suggester, "/greet t") == "/greet Team"
    assert await _suggest(suggester, "/GR") == "/greet"


async def test_keeps_the_typed_arguments():
    suggester = _suggester(ChoiceCompleter(["last"]))
    assert await _suggest(suggester, "/greet README.md l") == "/greet README.md last"
    assert await _suggest(suggester, "/greet README.md ") == "/greet README.md last"


async def test_offers_no_text_that_needs_quotes_before_it():
    """A suggestion is shown after the typed text, it can't add an opening quote."""
    suggester = _suggester(ChoiceCompleter(["My File", "MyFile"]))
    assert await _suggest(suggester, "/greet My") == "/greet MyFile"
    assert await _suggest(suggester, '/greet "My ') == '/greet "My File"'
    assert await _suggest(suggester, "/greet My ") == '/greet My "My File"'


async def test_case_sensitive():
    suggester = _suggester(ChoiceCompleter(["World"]), case_sensitive=True)
    assert await _suggest(suggester, "/greet w") is None
    assert await _suggest(suggester, "/greet W") == "/greet World"
    assert await _suggest(suggester, "/GR") is None


async def test_follows_changes_of_commands_and_completions():
    values = ["one"]
    suggester = _suggester(CallbackCompleter(lambda _ctx: values))
    assert await _suggest(suggester, "/greet ") == "/greet one"
    assert await _suggest(suggester, "/wa") is None
    values[:] = ["two"]
    suggester._store.register_command(Command(lambda: None, name="wave"))
    suggester._store.unregister_command("greet")
    assert await _suggest(suggester, "/wa") == "/wave"
    assert await _suggest(suggester, "/gr") is None
