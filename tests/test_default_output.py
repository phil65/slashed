"""Tests for the output writers."""

import io
import json
from typing import Any

import pytest

from slashed.output import DefaultOutputWriter


pytest.importorskip("rich")

from rich.table import Table


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def plain_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("FORCE_COLOR", "TTY_COMPATIBLE", "TTY_INTERACTIVE", "COLUMNS"):
        monkeypatch.delenv(name, raising=False)


async def printed(message: Any, file: io.StringIO, **kwargs: Any) -> str:
    await DefaultOutputWriter(file=file, **kwargs).print(message)
    return file.getvalue()


@pytest.mark.parametrize(
    "message",
    [
        json.dumps({"text": "some words " * 20}),
        "https://example.com/" + "a" * 100,
        "name\tvalue\na\t1",
        "trailing  \n\nlines\n",
    ],
)
async def test_messages_in_a_pipe_are_unchanged(message: str) -> None:
    assert await printed(message, io.StringIO()) == f"{message}\n"


async def test_markup_in_a_pipe_has_no_tags() -> None:
    assert await printed("[bold]a[/]\tb", io.StringIO(), markup=True) == "a\tb\n"


async def test_no_lines_are_wrapped_in_a_pipe_with_colors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setenv("TERM", "xterm")
    text = await printed("[red]" + "word " * 40 + "[/]", io.StringIO(), markup=True)
    assert "\x1b[" in text
    assert text.count("\n") == 1


async def test_a_terminal_wraps_words_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "20")
    text = await printed("one two three four five six", Terminal())
    assert [line.rstrip() for line in text.splitlines()] == ["one two three four", "five six"]
    url = "https://example.com/" + "a" * 30
    assert await printed(f"see {url}", Terminal(), color_system=None) == f"see {url}\n"


async def test_a_width_and_renderables_are_used() -> None:
    assert await printed("one two three", io.StringIO(), width=8) == "one two \nthree\n"
    table = Table("a long title", width=10)
    lines = (await printed(table, io.StringIO())).splitlines()
    assert {len(line) for line in lines} == {10}
