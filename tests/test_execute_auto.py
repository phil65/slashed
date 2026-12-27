"""`CommandStore.execute_command_auto`."""

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Annotated, Any, TypedDict

import pytest

from slashed import Command, CommandContext, CommandError, CommandStore, SlashedCommand
from slashed.context import ContextRegistry


if TYPE_CHECKING:
    from slashed.events import CommandExecutedEvent  # never imported at runtime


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


class Settings(TypedDict):
    """Context which is a dict."""

    env: str


type Alias = dict[str, str] | int


async def _generic(ctx: CommandContext[dict[str, str]]) -> Any:
    return ctx.data


async def _generic_union(ctx: CommandContext[Database | dict[str, str]]) -> Any:
    return ctx.data


async def _typed_dict(ctx: CommandContext[Settings]) -> Any:
    return ctx.data


async def _alias(ctx: CommandContext[Alias]) -> Any:
    return ctx.data


@pytest.mark.parametrize("func", [_generic, _generic_union, _typed_dict, _alias])
async def test_generic_context_types(func: Any):
    store = CommandStore(commands=[Command(func, name="show")])
    store.register_context("text")
    with pytest.raises(CommandError, match="No matching context found"):
        await store.execute_command_auto("show")
    store.register_context({"env": "dev"})
    assert await store.execute_command_auto("show") == {"env": "dev"}


async def _partial_target(ctx: CommandContext[Database], limit: int) -> str:
    return f"{ctx.get_data().name}:{limit}"


async def _positional_partial_target(prefix: str, ctx: CommandContext[Database]) -> str:
    return f"{prefix}:{ctx.get_data().name}"


class _CallableCmd:
    async def __call__(self, ctx: CommandContext[Database]) -> str:
        return ctx.get_data().name


async def _non_ctx_name(context: CommandContext[Database]) -> str:
    return context.get_data().name


async def _tc_sibling_unquoted(
    ctx: CommandContext[Database],
    extra: CommandExecutedEvent | None = None,
) -> str:
    return ctx.get_data().name


async def _tc_sibling_quoted(
    ctx: CommandContext[Database],
    extra: "CommandExecutedEvent | None" = None,  # noqa: UP037
) -> str:
    return ctx.get_data().name


async def _annotated_ctx(context: Annotated[CommandContext[Database], "meta"]) -> str:
    return context.get_data().name


class _SlashedNonCtxName(SlashedCommand):
    name = "slashed-non-ctx"

    async def execute_command(
        self,
        context: CommandContext[Database],
        extra: CommandExecutedEvent | None = None,
    ) -> str:
        return context.get_data().name


async def test_execute_auto_partial_callable_non_ctx_and_type_checking():
    store = CommandStore()
    store.register_context(Database(name="pg"))
    store.register_command(Command(partial(_partial_target, limit=5), name="p"))
    store.register_command(Command(partial(_positional_partial_target, "pre"), name="pp"))
    store.register_command(Command(_CallableCmd(), name="c"))
    store.register_command(Command(partial(_CallableCmd()), name="pc"))
    store.register_command(Command(_non_ctx_name, name="n"))
    store.register_command(Command(_tc_sibling_unquoted, name="tu"))
    store.register_command(Command(_tc_sibling_quoted, name="tq"))
    store.register_command(Command(_annotated_ctx, name="a"))
    store.register_command(_SlashedNonCtxName())

    assert await store.execute_command_auto("p") == "pg:5"
    assert await store.execute_command_auto("pp") == "pre:pg"
    assert await store.execute_command_auto("c") == "pg"
    assert await store.execute_command_auto("pc") == "pg"
    assert await store.execute_command_auto("n") == "pg"
    assert await store.execute_command_auto("tu") == "pg"
    assert await store.execute_command_auto("tq") == "pg"
    assert await store.execute_command_auto("a") == "pg"
    assert await store.execute_command_auto("slashed-non-ctx") == "pg"


def test_match_command_skips_partial_bound_ctx():
    registry = ContextRegistry()
    registry.register(Database(name="pg"))
    prebound = partial(_partial_target, ctx=None, limit=1)
    assert registry.match_command(Command(prebound, name="bound")) is None
