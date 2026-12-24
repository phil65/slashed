"""`CommandStore.execute_command_auto`."""

from dataclasses import dataclass
from typing import Any

import pytest

from slashed import Command, CommandContext, CommandError, CommandStore


@dataclass
class Database:
    """Registered context."""

    name: str = "main"


@pytest.fixture
def seen() -> list[Any]:
    return []


@pytest.fixture
def store(seen: list[Any]) -> CommandStore:
    async def deploy(ctx: CommandContext[Database], *, dry_run: bool = False) -> None:
        """Deploy it."""
        seen.append((ctx.data, dry_run))

    async def raw(ctx: CommandContext[Database], args: list[str], kwargs: dict[str, str]) -> None:
        seen.append((args, kwargs))

    async def anything(ctx: CommandContext[Any]) -> None:
        seen.append(ctx.data)

    async def meta(ctx: CommandContext[Database]) -> None:
        seen.append(dict(ctx.metadata))
        ctx.metadata["left"] = "over"

    raw_command = Command.from_raw(raw)
    raw_command.raw_args = True
    store = CommandStore(commands=[Command(deploy), raw_command, Command(anything), Command(meta)])
    store.register_builtin_commands()
    store.register_context(Database(), metadata={"a": 1, "b": 1})
    return store


async def test_flags_help_and_raw_arguments(store: CommandStore, seen: list[Any]):
    printed: list[str] = []
    store.output.connect(printed.append)
    await store.execute_command_auto("deploy --dry-run")
    await store.execute_command_auto("deploy --help")
    await store.execute_command_auto("raw git --version")
    assert seen == [(Database(), True), (["git", "--version"], {})]
    assert "Deploy it." in printed[0]


@pytest.mark.parametrize("line", ["", "  "])
async def test_empty_line(store: CommandStore, line: str):
    with pytest.raises(CommandError, match="Empty command"):
        await store.execute_command_auto(line)


async def test_commands_which_take_any_context(store: CommandStore, seen: list[Any]):
    printed: list[str] = []
    store.output.connect(printed.append)
    await store.execute_command_auto("help")
    assert "/deploy" in printed[0]
    await store.execute_command_auto("anything", fallback_context="fallback")
    await store.execute_command_auto("anything")
    assert seen == ["fallback", None]
    store.unregister_context(Database)
    with pytest.raises(CommandError, match="No matching context"):
        await store.execute_command_auto("deploy")


async def test_metadata_is_added_to_the_registered(store: CommandStore, seen: list[Any]):
    await store.execute_command_auto("meta", metadata={"b": 2, "c": 2})
    await store.execute_command_auto("meta")
    assert seen == [{"a": 1, "b": 2, "c": 2}, {"a": 1, "b": 1}]
