"""Tests for parse_args function, especially VAR_POSITIONAL (*args) handling."""

from collections.abc import Sequence
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal, NewType

import pytest

from slashed.annotations import Short
from slashed.base import Command, CommandContext, bool_flags, parse_args, parse_command
from slashed.exceptions import CommandError
from slashed.store import CommandStore


@pytest.fixture
def store() -> CommandStore:
    """Fixture providing command store."""
    return CommandStore()


@pytest.fixture
def context(store: CommandStore) -> CommandContext[None]:
    """Fixture providing command context."""
    return store.create_context(None)


# Module-level test functions for shorthand tests
# (needed because get_type_hints requires proper __globals__)
def _shorthand_func_basic(name: str, verbose: Annotated[bool, Short("v")] = False):
    pass


def _shorthand_func_multiple(
    verbose: Annotated[bool, Short("v")] = False,
    output: Annotated[str, Short("o")] = "stdout",
):
    pass


def _shorthand_func_with_context(ctx: CommandContext, verbose: Annotated[bool, Short("v")] = False):
    pass


def _shorthand_func_int(count: Annotated[int, Short("c")] = 1):
    pass


class TestParseArgsBasic:
    """Basic parse_args tests."""

    def test_no_args(self, context: CommandContext):
        """Test function with no arguments."""

        def func():
            pass

        call_args, call_kwargs = parse_args(func, context, [], {})
        assert call_args == []
        assert call_kwargs == {}

    def test_simple_positional(self, context: CommandContext):
        """Test function with simple positional args."""

        def func(name: str, value: str):
            pass

        call_args, call_kwargs = parse_args(func, context, ["alice", "bob"], {})
        assert call_args == ["alice", "bob"]
        assert call_kwargs == {}

    def test_simple_keyword(self, context: CommandContext):
        """Test function with keyword args."""

        def func(name: str, value: str = "default"):
            pass

        call_args, call_kwargs = parse_args(func, context, ["alice"], {"value": "custom"})
        assert call_args == ["alice"]
        assert call_kwargs == {"value": "custom"}

    def test_with_context_param(self, context: CommandContext):
        """Test function that takes context as first param."""

        def func(ctx: CommandContext, name: str):
            pass

        call_args, call_kwargs = parse_args(func, context, ["alice"], {})
        assert call_args[0] is context
        assert call_args[1] == "alice"
        assert call_kwargs == {}

    def test_missing_required_arg(self, context: CommandContext):
        """Test error when required arg is missing."""

        def func(name: str, value: str):
            pass

        with pytest.raises(CommandError, match="Missing required arguments"):
            parse_args(func, context, ["alice"], {})

    def test_too_many_positional_args(self, context: CommandContext):
        """Test error when too many positional args provided."""

        def func(name: str):
            pass

        with pytest.raises(CommandError, match="Too many positional arguments"):
            parse_args(func, context, ["alice", "bob", "charlie"], {})

    def test_unknown_kwarg(self, context: CommandContext):
        """Test error when unknown kwarg provided."""

        def func(name: str):
            pass

        with pytest.raises(CommandError, match="Unknown argument: unknown"):
            parse_args(func, context, ["alice"], {"unknown": "value"})

    def test_conflict_positional_and_keyword(self, context: CommandContext):
        """Test error when same arg provided positionally and as keyword."""

        def func(name: str, value: str):
            pass

        with pytest.raises(
            CommandError, match="Arguments provided both positionally and as keywords"
        ):
            parse_args(func, context, ["alice", "bob"], {"name": "charlie"})


class TestParseArgsVarPositional:
    """Tests for VAR_POSITIONAL (*args) handling - the bug we fixed."""

    def test_var_positional_simple(self, context: CommandContext):
        """Test function with *args collects extra positional args."""

        def func(*nodes: str):
            pass

        call_args, call_kwargs = parse_args(func, context, ["a", "b", "c"], {})
        assert call_args == ["a", "b", "c"]
        assert call_kwargs == {}

    def test_var_positional_with_keyword_only(self, context: CommandContext):
        """Test *args followed by keyword-only param - the main bug case."""

        def func(*nodes: str, name: str):
            pass

        # This was the failing case: alice, bob should go to *nodes, name via kwarg
        call_args, call_kwargs = parse_args(func, context, ["alice", "bob"], {"name": "crew"})
        assert call_args == ["alice", "bob"]
        assert call_kwargs == {"name": "crew"}

    def test_var_positional_with_keyword_only_default(self, context: CommandContext):
        """Test *args with keyword-only param that has default."""

        def func(*nodes: str, name: str = "default"):
            pass

        call_args, call_kwargs = parse_args(func, context, ["a", "b"], {})
        assert call_args == ["a", "b"]
        assert call_kwargs == {}

    def test_var_positional_missing_required_keyword_only(self, context: CommandContext):
        """Test error when required keyword-only param is missing."""

        def func(*nodes: str, name: str):
            pass

        with pytest.raises(CommandError, match=r"Missing required arguments.*name"):
            parse_args(func, context, ["alice", "bob"], {})

    def test_var_positional_with_context(self, context: CommandContext):
        """Test context + *args + keyword-only."""

        def func(ctx: CommandContext, *nodes: str, name: str):
            pass

        call_args, call_kwargs = parse_args(func, context, ["alice", "bob"], {"name": "crew"})
        assert call_args[0] is context
        assert call_args[1:] == ["alice", "bob"]
        assert call_kwargs == {"name": "crew"}

    def test_var_positional_with_regular_param_before(self, context: CommandContext):
        """Test regular param + *args + keyword-only."""

        def func(first: str, *rest: str, name: str):
            pass

        call_args, call_kwargs = parse_args(func, context, ["a", "b", "c"], {"name": "test"})
        # first="a" goes to first param, b, c go to *rest
        assert call_args == ["a", "b", "c"]
        assert call_kwargs == {"name": "test"}

    def test_var_positional_no_conflict_with_keyword_only(self, context: CommandContext):
        """Positional args should NOT conflict with keyword-only params."""

        def func(*nodes: str, name: str):
            pass

        # "name" is keyword-only, so providing positional args should NOT
        # raise a conflict error even if we provide many args
        call_args, call_kwargs = parse_args(func, context, ["a", "b", "c", "d"], {"name": "test"})
        assert call_args == ["a", "b", "c", "d"]
        assert call_kwargs == {"name": "test"}

    def test_var_positional_empty(self, context: CommandContext):
        """Test *args with no positional args provided."""

        def func(*nodes: str, name: str = "default"):
            pass

        call_args, call_kwargs = parse_args(func, context, [], {})
        assert call_args == []
        assert call_kwargs == {}

    def test_var_positional_with_multiple_keyword_only(self, context: CommandContext):
        """Test *args with multiple keyword-only params."""

        def func(*items: str, name: str, count: int = 1):
            pass

        call_args, call_kwargs = parse_args(
            func, context, ["a", "b"], {"name": "test", "count": "5"}
        )
        assert call_args == ["a", "b"]
        assert call_kwargs == {"name": "test", "count": 5}


class TestParseArgsVarKeyword:
    """Tests for VAR_KEYWORD (**kwargs) handling."""

    def test_var_keyword_simple(self, context: CommandContext):
        """Test function with **kwargs accepts any keyword args."""

        def func(**kwargs: str):
            pass

        call_args, call_kwargs = parse_args(func, context, [], {"a": "1", "b": "2"})
        assert call_args == []
        assert call_kwargs == {"a": "1", "b": "2"}

    def test_var_positional_and_keyword(self, context: CommandContext):
        """Test function with both *args and **kwargs."""

        def func(*args: str, **kwargs: str):
            pass

        call_args, call_kwargs = parse_args(func, context, ["a", "b"], {"x": "1", "y": "2"})
        assert call_args == ["a", "b"]
        assert call_kwargs == {"x": "1", "y": "2"}


class TestParseArgsTypeCoercion:
    """Tests for type coercion in parse_args."""

    def test_int_coercion(self, context: CommandContext):
        """Test integer type coercion."""

        def func(count: int):
            pass

        call_args, _call_kwargs = parse_args(func, context, ["42"], {})
        assert call_args == [42]
        assert isinstance(call_args[0], int)

    def test_float_coercion(self, context: CommandContext):
        """Test float type coercion."""

        def func(value: float):
            pass

        call_args, _call_kwargs = parse_args(func, context, ["3.14"], {})
        assert call_args == [3.14]
        assert isinstance(call_args[0], float)

    def test_bool_coercion(self, context: CommandContext):
        """Test boolean type coercion."""

        def func(flag: bool):
            pass

        call_args, _call_kwargs = parse_args(func, context, ["true"], {})
        assert call_args == [True]

        call_args, _call_kwargs = parse_args(func, context, ["false"], {})
        assert call_args == [False]

    def test_kwarg_coercion(self, context: CommandContext):
        """Test type coercion for keyword args."""

        def func(name: str, count: int = 1):
            pass

        _call_args, call_kwargs = parse_args(func, context, ["test"], {"count": "10"})
        assert call_kwargs == {"count": 10}
        assert isinstance(call_kwargs["count"], int)

    def test_keyword_only_coercion_with_var_positional(self, context: CommandContext):
        """Test type coercion for keyword-only params after *args."""

        def func(*items: str, count: int):
            pass

        call_args, call_kwargs = parse_args(func, context, ["a", "b"], {"count": "5"})
        assert call_args == ["a", "b"]
        assert call_kwargs == {"count": 5}
        assert isinstance(call_kwargs["count"], int)


class TestShorthandArgs:
    """Tests for shorthand argument support via Annotated[..., Short(...)]."""

    def test_shorthand_expansion(self, context: CommandContext):
        """Test that -v expands to --verbose when Short('v') is used."""
        call_args, call_kwargs = parse_args(_shorthand_func_basic, context, ["test"], {"v": "true"})
        assert call_args == ["test"]
        assert call_kwargs == {"verbose": True}

    def test_shorthand_multiple(self, context: CommandContext):
        """Test multiple shorthand parameters."""
        call_args, call_kwargs = parse_args(
            _shorthand_func_multiple, context, [], {"v": "true", "o": "file.txt"}
        )
        assert call_args == []
        assert call_kwargs == {"verbose": True, "output": "file.txt"}

    def test_shorthand_with_long_form(self, context: CommandContext):
        """Test that long form still works alongside shorthand definition."""
        call_args, call_kwargs = parse_args(
            _shorthand_func_basic, context, ["test"], {"verbose": "true"}
        )
        assert call_args == ["test"]
        assert call_kwargs == {"verbose": True}

    def test_shorthand_conflict_error(self, context: CommandContext):
        """Test error when both shorthand and long form provided."""
        with pytest.raises(CommandError, match="provided both as '-v' and '--verbose'"):
            parse_args(_shorthand_func_basic, context, [], {"v": "true", "verbose": "false"})

    def test_shorthand_with_context(self, context: CommandContext):
        """Test shorthand works with context parameter."""
        call_args, call_kwargs = parse_args(
            _shorthand_func_with_context, context, [], {"v": "true"}
        )
        assert call_args[0] is context
        assert call_kwargs == {"verbose": True}

    def test_shorthand_with_positional(self, context: CommandContext):
        """Test shorthand works with positional arguments."""
        call_args, call_kwargs = parse_args(_shorthand_func_basic, context, ["test"], {"v": "true"})
        assert call_args == ["test"]
        assert call_kwargs == {"verbose": True}

    def test_shorthand_type_coercion(self, context: CommandContext):
        """Test that type coercion works with shorthand."""
        _call_args, call_kwargs = parse_args(_shorthand_func_int, context, [], {"c": "42"})
        assert call_kwargs == {"count": 42}
        assert isinstance(call_kwargs["count"], int)

    def test_no_shorthand_single_char_passes_through(self, context: CommandContext):
        """Test that single-char kwargs without Short annotation pass through."""

        def func(**kwargs):
            pass

        # No Short annotation, so "v" stays as "v"
        _call_args, call_kwargs = parse_args(func, context, [], {"v": "value"})
        assert call_kwargs == {"v": "value"}


class TestParseCommandShorthand:
    """Tests for shorthand parsing in parse_command."""

    def test_parse_short_flag(self):
        """Test that -x value is parsed correctly."""
        parsed = parse_command("cmd -v true")
        assert parsed.name == "cmd"
        assert parsed.args.args == []
        assert parsed.args.kwargs == {"v": "true"}

    def test_parse_multiple_short_flags(self):
        """Test multiple short flags."""
        parsed = parse_command("cmd -v true -o output.txt")
        assert parsed.name == "cmd"
        assert parsed.args.kwargs == {"v": "true", "o": "output.txt"}

    def test_parse_mixed_short_and_long(self):
        """Test mixing short and long form arguments."""
        parsed = parse_command("cmd -v true --output file.txt")
        assert parsed.name == "cmd"
        assert parsed.args.kwargs == {"v": "true", "output": "file.txt"}

    def test_parse_short_with_positional(self):
        """Test short flags with positional arguments."""
        parsed = parse_command("cmd arg1 -v true arg2")
        assert parsed.name == "cmd"
        assert parsed.args.args == ["arg1", "arg2"]
        assert parsed.args.kwargs == {"v": "true"}

    def test_parse_short_missing_value(self):
        """Test error when short flag missing value."""
        with pytest.raises(CommandError, match="Missing value for argument: -v"):
            parse_command("cmd -v")

    def test_parse_numeric_not_short_flag(self):
        """Test that -1 is treated as positional, not a flag."""
        parsed = parse_command("cmd -1")
        assert parsed.args.args == ["-1"]
        assert parsed.args.kwargs == {}

    def test_parse_long_dash_not_short_flag(self):
        """Test that multi-char after dash is positional."""
        parsed = parse_command("cmd -abc")
        assert parsed.args.args == ["-abc"]
        assert parsed.args.kwargs == {}


def _bool_flags_func(
    ctx: CommandContext,
    path: str,
    *,
    dry_run: bool = False,
    wait: bool | None = True,
    verbose: Annotated[bool, Short("v")] = False,
    count: int = 1,
) -> None:
    pass


class TestBoolFlags:
    """Boolean parameters as flags without a value (`--force`, `--no-wait`)."""

    def test_bool_flags_of_a_function(self):
        assert bool_flags(_bool_flags_func) == {
            "dry_run",
            "dry-run",
            "wait",
            "verbose",
            "v",
        }

    @pytest.mark.parametrize(
        ("line", "args", "kwargs"),
        [
            ("cmd p --dry-run", ["p"], {"dry-run": "true"}),
            ("cmd --dry-run p", ["p"], {"dry-run": "true"}),
            ("cmd --dry-run false p", ["p"], {"dry-run": "false"}),
            ("cmd --dry-run=no p", ["p"], {"dry-run": "no"}),
            ("cmd p --no-wait", ["p"], {"wait": "false"}),
            ("cmd p --no_wait", ["p"], {"wait": "false"}),
            ("cmd -v p", ["p"], {"v": "true"}),
            ("cmd p --count 3", ["p"], {"count": "3"}),
        ],
    )
    def test_split(self, line: str, args: list[str], kwargs: dict[str, str]):
        parsed = parse_command(line, flags=bool_flags(_bool_flags_func))
        assert parsed.args.args == args
        assert parsed.args.kwargs == kwargs

    def test_other_flags_still_need_a_value(self):
        with pytest.raises(CommandError, match="Missing value for argument: --count"):
            parse_command("cmd p --count", flags=bool_flags(_bool_flags_func))

    def test_no_prefix_of_other_flags_is_kept(self):
        parsed = parse_command("cmd --no-cache 1", flags=bool_flags(_bool_flags_func))
        assert parsed.args.kwargs == {"no-cache": "1"}

    async def test_execute(self, store: CommandStore, context: CommandContext):
        got: list[tuple[str, bool, bool | None, bool]] = []

        async def run(
            ctx: CommandContext,
            path: str,
            *,
            dry_run: bool = False,
            wait: bool | None = True,
            verbose: Annotated[bool, Short("v")] = False,
        ) -> None:
            got.append((path, dry_run, wait, verbose))

        store.register_command(Command(run, name="run"))
        await store.execute_command("run p --dry-run --no-wait -v", context)
        await store.execute_command("run --dry-run p", context)
        assert got == [("p", True, False, True), ("p", True, True, False)]

    async def test_shell_executor(self, store: CommandStore, context: CommandContext):
        got: list[bool] = []

        async def run(ctx: CommandContext, *, force: bool = False) -> None:
            got.append(force)

        store.register_command(Command(run, name="run"))
        result = await store.execute_shell("run --force && run --no-force", context)
        assert result.exit_code == 0
        assert got == [True, False]

    def test_invalid_bool_value_is_an_error(self, context: CommandContext):
        def func(flag: bool):
            pass

        with pytest.raises(CommandError, match="Cannot convert 'maybe' to bool"):
            parse_args(func, context, ["maybe"], {})


def _search(ctx: CommandContext, pattern: str, *, type: str = "any"):  # noqa: A002
    pass


def _copy(ctx: CommandContext, source: str, *, to: str):
    pass


def test_positional_words_dont_fill_keyword_only_params(context: CommandContext):
    with pytest.raises(CommandError, match=r"Expected at most 1 \(\['pattern'\]\), got 2"):
        parse_args(_search, context, ["foo", "bar"], {})
    with pytest.raises(CommandError, match="Too many positional arguments"):
        parse_args(_copy, context, ["a", "b"], {})
    with pytest.raises(CommandError, match=r"Missing required arguments: \['to'\]"):
        parse_args(_copy, context, ["a"], {})
    assert parse_args(_copy, context, ["a"], {"to": "b"}) == ([context, "a"], {"to": "b"})


def _named_and_variadic(
    ctx: CommandContext, count: int, *args: str, force: bool = False, **kwargs: str
):
    pass


def test_named_params_next_to_args_and_kwargs(context: CommandContext):
    """`*args, **kwargs` don't switch off conversion and checks of the named parameters."""
    parsed = parse_args(_named_and_variadic, context, ["3", "4"], {"force": "false", "x": "1"})
    assert parsed == ([context, 3, "4"], {"force": False, "x": "1"})
    with pytest.raises(CommandError, match="Cannot convert 'abc' to int"):
        parse_args(_named_and_variadic, context, ["abc"], {})
    with pytest.raises(CommandError, match=r"Missing required arguments: \['count'\]"):
        parse_args(_named_and_variadic, context, [], {"x": "1"})


def _numbers(ctx: CommandContext, *numbers: int, **weights: float):
    pass


def test_values_of_args_and_kwargs_are_converted(context: CommandContext):
    parsed = parse_args(_numbers, context, ["1", "2"], {"a": "0.5"})
    assert parsed == ([context, 1, 2], {"a": 0.5})
    with pytest.raises(CommandError, match="Cannot convert 'x' to int for parameter 'numbers'"):
        parse_args(_numbers, context, ["1", "x"], {})
    with pytest.raises(CommandError, match="Cannot convert 'x' to float for parameter 'a'"):
        parse_args(_numbers, context, [], {"a": "x"})


async def test_raw_command_gets_strings(store: CommandStore, context: CommandContext):
    got: list[object] = []
    command = Command.from_raw(lambda _ctx, args, kwargs: got.append((args, kwargs)), name="raw")
    store.register_command(command)
    await store.execute_command("raw 1 --n 2 --flag true", context)
    assert got == [(["1"], {"n": "2", "flag": "true"})]


def _connect(host: str, port: int, *, dry_run: Annotated[bool, Short("d")] = False):
    return host, port, dry_run


class _Connect:
    def __call__(self, host: str, port: int, *, dry_run: Annotated[bool, Short("d")] = False):
        return host, port, dry_run


@pytest.mark.parametrize(
    ("func", "args"),
    [
        pytest.param(_connect, "localhost 5", id="function"),
        pytest.param(partial(_connect, "localhost"), "5", id="partial"),
        pytest.param(_Connect(), "localhost 5", id="callable"),
        pytest.param(partial(_Connect(), "localhost"), "5", id="partial-callable"),
        pytest.param(partial(_connect, host="localhost"), "--port 5", id="keyword-bound"),
    ],
)
@pytest.mark.parametrize(("flag", "dry_run"), [("", False), (" --dry-run", True), (" -d", True)])
async def test_command_callable_type_hints(
    store: CommandStore, func, args: str, flag: str, dry_run: bool
):
    store.register_command(Command(func, name="connect"))
    assert await store.execute_command_with_context(f"connect {args}{flag}") == (
        "localhost",
        5,
        dry_run,
    )


async def test_partial_bound_parameter_not_a_flag(store: CommandStore):
    def command(bound: Annotated[bool, Short("b")], port: int, *, dry_run: bool = False):
        return bound, port, dry_run

    func = partial(command, True)
    assert bool_flags(func) == {"dry_run", "dry-run"}
    store.register_command(Command(func, name="connect"))
    assert await store.execute_command_with_context("connect 5 --dry-run") == (True, 5, True)


async def test_raw_command_accepts_ctx_keyword(store: CommandStore, context: CommandContext):
    command = Command.from_raw(lambda ctx, args, kwargs: (ctx, args, kwargs), name="raw")
    store.register_command(command)
    result = await store.execute_command("raw 1 --ctx 5 --name test", context)
    assert result == (context, ["1"], {"ctx": "5", "name": "test"})


@pytest.mark.parametrize(
    ("kind", "args", "port"),
    [("direct", "localhost 5", 5), ("partial", "5", 5), ("partial-explicit", "5.5", 5.5)],
)
async def test_callable_explicit_annotations(store: CommandStore, kind: str, args: str, port):
    class Handler:
        def __call__(self, host, port):
            return host, port

    handler = Handler()
    handler.__annotations__ = {"port": int}
    func = handler if kind == "direct" else partial(handler, "localhost")
    if kind == "partial-explicit":
        func.__annotations__ = {"port": float}
    store.register_command(Command(func, name="connect"))
    result = await store.execute_command_with_context(f"connect {args}")
    assert result == ("localhost", port)
    assert type(result[1]) is type(port)


@pytest.mark.parametrize("bound_context", [False, True])
async def test_partial_bound_context(store: CommandStore, bound_context: bool):
    def command(injected: CommandContext[str], port: int):
        return injected.data, port

    context = store.create_context("current")
    if bound_context:
        func = partial(command, injected=store.create_context("bound"))
        args = "--port 5"
    else:
        func = partial(command, port=5)
        args = ""
    cmd = Command(func, name="connect")
    store.register_command(cmd)
    result = await store.execute_command(f"connect {args}", context)
    assert result == ("bound" if bound_context else "current", 5)


class _Color(Enum):
    RED = "red"
    BLUE = "blue"


type _Mode = Literal["fast", "slow"]
type _Flag = Annotated[bool, "documented"]
type _Unresolved = Missing | int  # type: ignore[name-defined]  # noqa: F821


@pytest.mark.parametrize(
    ("annotation", "word", "expected"),
    [
        (int | str, "5", 5),
        (int | str, "bob", "bob"),
        (str | int, "5", "5"),
        (int | float, "1.5", 1.5),
        (int | float, "2", 2),
        (int | bool | None, "yes", True),
        (Annotated[int | float, "doc"] | None, "1.5", 1.5),
        (Literal["fast", "slow"], "slow", "slow"),
        (Literal["fast"] | None, "fast", "fast"),
        (Literal["auto"] | int, "3", 3),
        (Literal[1, 2, "2"], "2", 2),
        (Literal[True, "auto"], "true", True),
        (Literal[_Color.RED], "red", _Color.RED),
        (_Mode, "slow", "slow"),
        (_Flag | None, "no", False),
        (_Unresolved, "5", "5"),
        (list[str], "src", ["src"]),
        (list[str] | None, "src", ["src"]),
        (list[int], "3", [3]),
        (list, "src", ["src"]),
        (Sequence[Path | int], "3", ["3"]),
        (tuple[int, ...], "3", (3,)),
        (set[str], "a", {"a"}),
        (frozenset[Literal["a", "b"]], "a", {"a"}),
        # A collection only if nothing else takes the word
        (list[str] | str, "x", "x"),
        (list[int] | int, "3", 3),
        (tuple[int, str], "3", "3"),
        # Other types get the text
        (Path, "a/b", "a/b"),
        (dict[str, int], "a", "a"),
        (Any, "5", "5"),
    ],
)
async def test_word_is_converted_to_the_annotated_type(
    context: CommandContext, annotation: Any, word: str, expected: object
):
    def func(value): ...

    func.__annotations__ = {"value": annotation}
    for args, kwargs in (([word], {}), ([], {"value": word})):
        call_args, call_kwargs = parse_args(func, context, args, kwargs)
        [value] = [*call_args, *call_kwargs.values()]
        assert value == expected
        assert type(value) is type(expected) or isinstance(value, frozenset)


@pytest.mark.parametrize(
    ("annotation", "message"),
    [
        (Literal["fast", "slow"], r"Invalid value 'x' .* expected one of \['fast', 'slow'\]"),
        (Literal[1, True] | None, r"expected one of \['1', 'true'\]"),
        (int | float, "Cannot convert 'x' to int | float for parameter 'value'"),
        (int | None, "Cannot convert 'x' to int for parameter 'value': invalid literal"),
        (list[int], "Cannot convert 'x' to int for parameter 'value'"),
    ],
)
async def test_word_which_does_not_fit_the_annotated_type(
    context: CommandContext, annotation: Any, message: str
):
    def func(value): ...

    func.__annotations__ = {"value": annotation}
    with pytest.raises(CommandError, match=message):
        parse_args(func, context, ["x"], {})


async def test_flag_with_an_aliased_bool(store: CommandStore):
    def command(*, dry_run: _Flag | None = None):
        return dry_run

    store.register_command(Command(command))
    assert await store.execute_command_with_context("command --dry-run") is True


@pytest.mark.parametrize(
    ("line", "args", "kwargs"),
    [
        ("say -- --hello", ["--hello"], {}),
        ("say hi -- --there x", ["hi", "--there", "x"], {}),
        ("say --flag 1 -- --other -v --", ["--other", "-v", "--"], {"flag": "1"}),
        ("say --", [], {}),
    ],
)
def test_double_dash_ends_flag_parsing(line: str, args: list[str], kwargs: dict[str, str]):
    parsed = parse_command(line)
    assert parsed.args.args == args
    assert parsed.args.kwargs == kwargs


async def test_double_dash_passes_flag_like_words_and_help_positionally(store: CommandStore):
    async def say(
        ctx: CommandContext[Any], text: str = "", *more: str
    ) -> tuple[str, tuple[str, ...]]:
        return text, more

    store.register_command(Command(say))
    assert await store.execute_command_with_context("say -- --hello") == ("--hello", ())
    assert await store.execute_command_with_context("say hi -- --there x") == (
        "hi",
        ("--there", "x"),
    )
    assert await store.execute_command_with_context("say -- --help") == ("--help", ())
    result = await store.execute_shell_with_context("say -- --hello --there")
    assert result.exit_code == 0
    assert "--hello" in result.stdout
    assert "--there" in result.stdout


@pytest.mark.parametrize(
    "hint", [str, int | None, Annotated[str, Short("c")], Literal["a", "7"], list[str]]
)
async def test_context_as_the_name_of_an_argument(hint: Any) -> None:
    def use(context, namespace: str = "default"):
        got.append((context, namespace))

    use.__annotations__["context"] = hint
    got: list[Any] = []
    command = Command(use)
    assert command.usage == "<context> [--namespace <value>]"
    store = CommandStore()
    store.register_command(command)
    ctx = store.create_context(None)
    await store.execute_command("use 7", ctx)
    await store.execute_command("use --context 7 --namespace x", ctx)
    value = {int | None: 7, list[str]: ["7"]}.get(hint, "7")
    assert got == [(value, "default"), (value, "x")]


async def test_context_by_name() -> None:
    type Ctx = CommandContext[Any]

    def plain(ctx, word: str):
        got.append((ctx, word))

    def loose(context: Any, word: str):
        got.append((context, word))

    def alias(context: Ctx, word: str):
        got.append((context, word))

    def union(ctx: CommandContext[int] | CommandContext[str], word: str):
        got.append((ctx, word))

    def other(ctx: "Unknown", word: str):  # noqa: F821, UP037
        got.append((ctx, word))

    got: list[Any] = []
    store = CommandStore()
    ctx = store.create_context(None)
    for func in (plain, loose, alias, union, other):
        store.register_command(Command(func))
        await store.execute_command(f"{func.__name__} x", ctx)
    assert got == [(ctx, "x")] * 5


UserId = NewType("UserId", int)
AdminId = NewType("AdminId", UserId)
type Maybe[T] = T | None
type Same[T] = T
type Either[A, B] = B | list[A]
type Number[T] = Annotated[Maybe[T], "a note"]
type Whole[T] = int
type Many[*Ts] = tuple[*Ts]


@pytest.mark.parametrize(
    ("hint", "expected"),
    [
        (UserId, 5),
        (AdminId, 5),
        (UserId | None, 5),
        (Maybe[int], 5),
        (Maybe[UserId], 5),
        (Same[int], 5),
        (Either[float, int], 5),
        (Number[float], 5.0),
        (Whole[str], 5),
        (Maybe, "5"),
        (Many[int, str], "5"),
    ],
)
def test_new_types_and_generic_aliases(context: CommandContext, hint: Any, expected: Any) -> None:
    def func(value):
        pass

    func.__annotations__["value"] = hint
    (value,), _ = parse_args(func, context, ["5"], {})
    assert value == expected
    assert type(value) is type(expected)
    if expected != "5":
        with pytest.raises(CommandError):
            parse_args(func, context, ["x"], {})


def test_flags_with_a_new_type_or_a_generic_alias() -> None:
    def func(a: NewType("Flag", bool) = False, b: Maybe[bool] = None):
        pass

    assert bool_flags(func) == {"a", "b"}


async def test_a_repeated_flag_fills_a_list() -> None:
    async def tag(
        ctx: CommandContext[Any],
        *,
        name: Annotated[list[str], Short("n")] = [],  # noqa: B006
        ids: set[int] | None = None,
        either: int | list[int] = 0,
        level: int = 0,
        **rest: str,
    ) -> None:
        got.append((name, ids, either, level, rest))

    got: list[Any] = []
    store = CommandStore()
    store.register_command(Command(tag))
    ctx = store.create_context(None)
    await store.execute_command("tag --name a --name=b --name 'c d' --ids 1 --ids 2", ctx)
    await store.execute_shell("tag -n a -n b --either 1 --either 2", ctx)
    # One value for the others: the last one
    await store.execute_command("tag --level 1 --level 2 --either 3 --x a --x b", ctx)
    assert got == [
        (["a", "b", "c d"], {1, 2}, 0, 0, {}),
        (["a", "b"], None, [1, 2], 0, {}),
        ([], None, 3, 2, {"x": "b"}),
    ]
    with pytest.raises(CommandError, match="Cannot convert 'x' to int"):
        await store.execute_command("tag --ids x --ids 2", ctx)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("probe --a 1", "Missing required arguments"),
        ("probe 1 --a 2", "Unknown argument: a"),
    ],
)
async def test_positional_only_flags_are_rejected(store, line, message):
    def probe(a: int, /, b: str = "x"):
        pytest.fail("Invalid arguments reached the command")

    store.register_command(Command(probe))
    with pytest.raises(CommandError, match=message):
        await store.execute_command_with_context(line)


async def test_positional_only_name_can_be_a_separate_keyword(store):
    seen = []

    def probe(a: int, /, **kwargs: str):
        seen.append((a, kwargs))

    store.register_command(Command(probe))
    await store.execute_command_with_context("probe 7 --a world")
    assert seen == [(7, {"a": "world"})]


async def test_positional_only_required_is_not_filled_by_keyword(store):
    def probe(a: int, /, **kwargs: str):
        pytest.fail("Missing argument reached the command")

    store.register_command(Command(probe))
    with pytest.raises(CommandError, match="Missing required arguments"):
        await store.execute_command_with_context("probe --a 7")


async def test_positional_only_default_is_not_filled_by_keyword(store):
    seen = []

    def probe(a: int = 1, /, **kwargs: str):
        seen.append((a, kwargs))

    store.register_command(Command(probe))
    await store.execute_command_with_context("probe --a world")
    assert seen == [(1, {"a": "world"})]


async def test_positional_only_keyword_spelling_is_preserved(store):
    seen = []

    def probe(dry_run: int = 1, /, *, file_name: str = "old", **kwargs: str):
        seen.append((dry_run, file_name, kwargs))

    store.register_command(Command(probe))
    await store.execute_command_with_context("probe --dry-run dash --dry_run raw --file-name new")
    assert seen == [(1, "new", {"dry-run": "dash", "dry_run": "raw"})]


async def test_positional_only_context_and_keyword_binding(store):
    seen = []

    def probe(ctx: CommandContext, a: int, /, **kwargs: str):
        seen.append((ctx, a, kwargs))

    store.register_command(Command(probe))
    context = store.create_context(None)
    await store.execute_command("probe 7 --ctx world --a text", context)
    assert seen == [(context, 7, {"ctx": "world", "a": "text"})]


async def test_positional_only_bool_does_not_make_a_boolean_flag(store):
    seen = []

    def probe(enabled: bool, /, **kwargs: str):
        seen.append((enabled, kwargs))

    store.register_command(Command(probe))
    await store.execute_command_with_context("probe true --enabled value")
    assert seen == [(True, {"enabled": "value"})]


async def test_positional_only_shorthand_does_not_rename_keyword(store):
    seen = []

    def probe(enabled: Annotated[str, Short("e")], /, **kwargs: str):
        seen.append((enabled, kwargs))

    store.register_command(Command(probe))
    await store.execute_command_with_context("probe original -e value --enabled exact")
    assert seen == [("original", {"e": "value", "enabled": "exact"})]
