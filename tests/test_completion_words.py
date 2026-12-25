"""Completion of the word under the cursor, with real prompt_toolkit documents."""

from typing import TYPE_CHECKING, Any

import pytest

from slashed import Command, CommandRouter, CommandStore
from slashed.completers import (
    ChoiceCompleter,
    EnvVarCompleter,
    KeywordCompleter,
    MultiValueCompleter,
    PathCompleter,
)
from slashed.completion import CompletionContext


if TYPE_CHECKING:
    import pathlib

    from slashed.completion import CompletionProvider


pytest.importorskip("prompt_toolkit")

from prompt_toolkit.document import Document


async def _texts(provider: CompletionProvider, line: str) -> list[str]:
    context = CompletionContext[Any](Document(line))
    return [item.text async for item in provider.get_completions(context)]


@pytest.mark.parametrize("line", ["/cmd {}", "{}"])
@pytest.mark.parametrize("word", ["--ver", "$ZZ", "src/ma", "src/", "feature-o", "a.b", "", "a,b"])
def test_current_word_ends_at_whitespace(line: str, word: str):
    assert CompletionContext[Any](Document(line.format(word))).current_word == word


@pytest.mark.parametrize("start", ["--env=", '"', "'", '--env="', "a --env=", "--env "])
async def test_value_after_an_option_name_or_quote(start: str):
    from slashed.prompt_toolkit_completer import PromptToolkitCompleter

    completer = ChoiceCompleter(["staging", "prod"])
    store = CommandStore(commands=[Command(lambda: None, name="deploy", completer=completer)])
    completions = PromptToolkitCompleter[Any](store).get_completions_async(
        Document(f"/deploy {start}sta"), complete_event=None
    )
    assert [(c.text, c.start_position) async for c in completions] == [("staging", -3)]


async def test_completers_match_words_with_punctuation(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZZ_SLASHED", "1")
    assert await _texts(KeywordCompleter({"verbose": "", "level": ""}), "/c --ver") == ["--verbose"]
    assert await _texts(EnvVarCompleter(), "/c $ZZ_SL") == ["$ZZ_SLASHED"]
    choices = ChoiceCompleter(["feature-one", "feature-two", "other"])
    assert await _texts(choices, "/c feature-o") == ["feature-one"]


async def test_path_completer_looks_into_subdirectories(tmp_path: pathlib.Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("")
    (tmp_path / "src" / "util.py").write_text("")
    (tmp_path / "math.py").write_text("")
    completer = PathCompleter(base_path=tmp_path)
    main, util = (str(completer.base_path / "src" / name) for name in ("main.py", "util.py"))
    assert await _texts(completer, "/open src/ma") == [main]
    assert sorted(await _texts(completer, "/open src/")) == [main, util]


async def test_router_completes_a_partial_route():
    router: CommandRouter[str, str] = CommandRouter("global", CommandStore())
    router.add_route("db", "db")
    router.add_route("fs", "fs")
    context = CompletionContext[Any](Document("@d"), router.commands.create_context(None))
    assert [item.text async for item in router.get_completions(context)] == ["@db"]


async def test_multi_value_completer_replaces_the_current_word():
    completer = MultiValueCompleter(ChoiceCompleter(["alpha", "beta"]))
    assert await _texts(completer, "/tags al") == ["alpha"]
    assert await _texts(completer, "/tags alpha,be") == ["alpha,beta"]
    assert await _texts(completer, "/tags alpha,") == ["alpha,alpha", "alpha,beta"]
    assert await _texts(completer, "/tags a,b c,be") == ["c,beta"]


async def test_prompt_toolkit_completes_the_second_value():
    from slashed.prompt_toolkit_completer import PromptToolkitCompleter

    completer = MultiValueCompleter(ChoiceCompleter(["alpha", "beta"]))
    store = CommandStore(commands=[Command(lambda: None, name="tags", completer=completer)])
    completions = PromptToolkitCompleter[Any](store).get_completions_async(
        Document("/tags alpha,be"), complete_event=None
    )
    assert [(c.text, c.start_position) async for c in completions] == [("alpha,beta", -8)]
