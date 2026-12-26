"""Completion of the word under the cursor, with real prompt_toolkit documents."""

import os
from typing import TYPE_CHECKING, Any

import pytest

from slashed import Command, CommandRouter, CommandStore
from slashed.base import split_words
from slashed.completers import (
    ChoiceCompleter,
    EnvVarCompleter,
    KeywordCompleter,
    MultiValueCompleter,
    PathCompleter,
)
from slashed.completion import CompletionContext, CompletionItem, insert_completion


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
    [completion] = [c async for c in completions]
    quote = start[-1] if start[-1] in "\"'" else ""
    assert completion.text == f"{quote}staging{quote}"
    assert completion.start_position == -len(f"{quote}sta")
    assert completion.display_text == "staging"


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("My", '"My Notes.md"'),
        ('"My No', '"My Notes.md"'),
        ("'My No", "'My Notes.md'"),
        (r"My\ No", '"My Notes.md"'),
        ('My" No', '"My Notes.md"'),
        ('"My No"', '"My Notes.md"'),
        ("--file=My", '--file="My Notes.md"'),
        ('"My Dir/"no', '"My Dir/notes"'),
        ("it's", '"it\'s"'),
        ("'it", '"it\'s"'),
        ("don't My", 'don\'t "My Notes.md"'),
        ("a 'b c' it", "a 'b c' \"it's\""),
        ("say", r'"say \"hi\""'),
        (r"C:\Us", r'"C:\\Users"'),
        ('"C:\\Us', r'"C:\\Users"'),
        ("$HO", "$HOME"),
        ("~/f", "~/file"),
        ("--po", "--port 80"),
    ],
)
async def test_accepted_values_stay_one_argument(typed: str, expected: str):
    """A value is quoted if it needs quotes, and replaces the whole word with its quotes."""
    names = ["My Notes.md", "My Dir/notes", "it's", 'say "hi"', r"C:\Users", "$HOME", "~/file"]
    items = [*map(CompletionItem, names), CompletionItem("--port 80", quote=False)]

    def complete(context: CompletionContext[Any]) -> list[CompletionItem]:
        return [item for item in items if item.text.startswith(context.current_word)]

    context = CompletionContext[Any](Document(f"/open {typed}"))
    item = complete(context)[0]
    line = insert_completion(f"/open {typed}", item)
    assert line == f"/open {expected}"
    if item.quote:
        assert split_words(line)[-1].removeprefix("--file=") == item.text
        # Completing it again changes nothing
        assert CompletionContext[Any](Document(line)).current_word == item.text


@pytest.mark.parametrize(
    ("line", "args", "position"),
    [
        ("/cmd", [], 0),
        ("/cmd ", [], 0),
        ('/cmd "a b" c', ["a b", "c"], 1),
        ('/cmd "a b', ["a b"], 0),
        ("/cmd a\\ b ", ["a b"], 1),
        ("/cmd --env='a b", ["--env=a b"], 0),
        ("/cmd don't do", ["don't", "do"], 1),
    ],
)
def test_quotes_group_the_arguments(line: str, args: list[str], position: int):
    context = CompletionContext[Any](Document(line))
    assert context.command_name == "cmd"
    assert context.command_args == args
    assert context.arg_position == position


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


async def test_path_completer_treats_a_name_as_the_start_of_names(tmp_path: pathlib.Path):
    for name in ("run", "run.log", ".hidden", "other"):
        (tmp_path / name).write_text("")
    for name in ("src", "src2"):
        (tmp_path / name).mkdir()
    (tmp_path / "src" / "main.py").write_text("")
    (tmp_path / "src" / ".env").write_text("")
    completer = PathCompleter(base_path=tmp_path)

    async def names(word: str) -> list[str]:
        context = CompletionContext[Any](Document(f"/open {word}"))
        items = [item async for item in completer.get_completions(context)]
        return sorted(item.display.replace(os.sep, "/") for item in items if item.display)

    assert await names("run") == ["run", "run.log"]
    assert await names("src") == ["src", "src2"]
    assert await names("src/") == ["src/main.py"]
    assert await names(".hi") == [".hidden"]
    assert await names("src/.e") == ["src/.env"]
    assert await names("src/.") == ["src/.env", "src/main.py"]
    assert await names(".") == [".hidden", "other", "run", "run.log", "src", "src2"]
    assert await names("") == ["other", "run", "run.log", "src", "src2"]
    assert await names("src/..") == await names("src/../") == await names("")
    assert await names(f"'{tmp_path}/ru") == ["run", "run.log"]


async def test_path_completer_matches_the_name_of_a_symlink(tmp_path: pathlib.Path):
    (tmp_path / "releases" / "5").mkdir(parents=True)
    try:
        (tmp_path / "current").symlink_to(tmp_path / "releases" / "5", target_is_directory=True)
    except OSError:
        pytest.skip("no permission to create symlinks")
    context = CompletionContext[Any](Document("/open current"))
    completer = PathCompleter(base_path=tmp_path)
    assert [item.display async for item in completer.get_completions(context)] == ["current"]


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


async def test_inline_keyword_values():
    completer = KeywordCompleter({"level": ""}, ChoiceCompleter(["low", "high"]))
    assert await _texts(completer, "/c --level=") == ["low", "high"]
    assert await _texts(completer, "/c other --level=l") == ["low"]
    assert await _texts(completer, "/c --level=low ") == []
