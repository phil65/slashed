"""Tests for shell executor with pipes and chaining."""

import pytest

from slashed import (
    Command,
    CommandContext,
    CommandError,
    CommandExecutedEvent,
    CommandResult,
    CommandStore,
    ExitCommandError,
    ShellExecutor,
    SlashedCommand,
)


class EchoCommand(SlashedCommand):
    """Echo arguments to stdout."""

    name = "echo"
    category = "test"

    async def execute_command(self, ctx: CommandContext[None], *args: str) -> CommandResult:
        return CommandResult(stdout=" ".join(args) + "\n")


class CatCommand(SlashedCommand):
    """Output stdin or literal text."""

    name = "cat"
    category = "test"

    async def execute_command(
        self,
        ctx: CommandContext[None],
        text: str | None = None,
    ) -> CommandResult:
        # If text provided, output it; otherwise output stdin
        if text:
            return CommandResult(stdout=text + "\n")
        return CommandResult(stdout=ctx.stdin)


class GrepCommand(SlashedCommand):
    """Filter lines matching pattern."""

    name = "grep"
    category = "test"

    async def execute_command(self, ctx: CommandContext[None], pattern: str) -> CommandResult:
        lines = ctx.stdin.splitlines()
        matches = [line for line in lines if pattern in line]
        return CommandResult(stdout="\n".join(matches) + "\n" if matches else "")


class HeadCommand(SlashedCommand):
    """Output first N lines."""

    name = "head"
    category = "test"

    async def execute_command(self, ctx: CommandContext[None], n: int = 10) -> CommandResult:
        lines = ctx.stdin.splitlines()
        result = lines[:n]
        return CommandResult(stdout="\n".join(result) + "\n" if result else "")


class WcCommand(SlashedCommand):
    """Count lines in stdin."""

    name = "wc"
    category = "test"

    async def execute_command(self, ctx: CommandContext[None]) -> CommandResult:
        lines = ctx.stdin.splitlines()
        # Filter empty lines for count
        count = len([line for line in lines if line])
        return CommandResult(stdout=f"{count}\n")


class TrueCommand(SlashedCommand):
    """Always succeed."""

    name = "true"
    category = "test"

    async def execute_command(self, ctx: CommandContext[None]) -> CommandResult:
        return CommandResult(exit_code=0)


class FalseCommand(SlashedCommand):
    """Always fail."""

    name = "false"
    category = "test"

    async def execute_command(self, ctx: CommandContext[None]) -> CommandResult:
        return CommandResult(exit_code=1)


@pytest.fixture
def store() -> CommandStore:
    """Create a store with test commands."""
    store = CommandStore()
    store.register_command(EchoCommand)
    store.register_command(CatCommand)
    store.register_command(GrepCommand)
    store.register_command(HeadCommand)
    store.register_command(WcCommand)
    store.register_command(TrueCommand)
    store.register_command(FalseCommand)
    return store


@pytest.fixture
def executor(store: CommandStore) -> ShellExecutor:
    """Create a shell executor."""
    return ShellExecutor(store)


async def test_echo(store: CommandStore) -> None:
    """Test simple echo command."""
    result = await store.execute_shell_with_context("echo hello world")
    assert result.stdout == "hello world\n"
    assert result.exit_code == 0


async def test_unknown_command(store: CommandStore) -> None:
    """Test unknown command returns error."""
    result = await store.execute_shell_with_context("unknown_cmd")
    assert result.exit_code == 127  # noqa: PLR2004
    assert "Unknown command" in result.stderr


async def test_simple_pipe(store: CommandStore) -> None:
    """Test simple two-command pipe."""
    result = await store.execute_shell_with_context("echo hello | cat")
    assert result.stdout == "hello\n"
    assert result.exit_code == 0


async def test_multi_pipe(store: CommandStore) -> None:
    """Test multiple pipes."""
    # echo outputs three lines, grep filters to "error" lines, wc counts
    result = await store.execute_shell_with_context(
        'cat "line1\nerror line\nline3" | grep error | wc'
    )
    assert result.stdout.strip() == "1"


async def test_pipe_with_filtering(store: CommandStore) -> None:
    """Test pipe with grep filtering."""
    result = await store.execute_shell_with_context('cat "foo\nbar\nbaz\nfoobar" | grep foo')
    assert "foo" in result.stdout
    assert "bar" in result.stdout or "foobar" in result.stdout
    assert "baz" not in result.stdout


async def test_pipe_head(store: CommandStore) -> None:
    """Test pipe with head limiting output."""
    result = await store.execute_shell_with_context('cat "1\n2\n3\n4\n5" | head --n 2')
    lines = result.stdout.strip().split("\n")
    assert len(lines) == 2  # noqa: PLR2004
    assert lines[0] == "1"
    assert lines[1] == "2"


async def test_and_success(store: CommandStore) -> None:
    """Test && runs second command on success."""
    result = await store.execute_shell_with_context("true && echo success")
    assert result.stdout == "success\n"
    assert result.exit_code == 0


async def test_and_failure(store: CommandStore) -> None:
    """Test && skips second command on failure."""
    result = await store.execute_shell_with_context("false && echo should_not_run")
    assert "should_not_run" not in result.stdout
    assert result.exit_code == 1


async def test_or_success(store: CommandStore) -> None:
    """Test || skips second command on success."""
    result = await store.execute_shell_with_context("true || echo should_not_run")
    assert "should_not_run" not in result.stdout
    assert result.exit_code == 0


async def test_or_failure(store: CommandStore) -> None:
    """Test || runs second command on failure."""
    result = await store.execute_shell_with_context("false || echo fallback")
    assert result.stdout == "fallback\n"
    assert result.exit_code == 0


async def test_sequential(store: CommandStore) -> None:
    """Test ; runs both commands regardless."""
    result = await store.execute_shell_with_context("false ; echo runs_anyway")
    assert result.stdout == "runs_anyway\n"


async def test_complex_chain(store: CommandStore) -> None:
    """Test complex chaining."""
    result = await store.execute_shell_with_context("false || echo recovered && echo continued")
    assert "recovered" in result.stdout
    assert "continued" in result.stdout


def test_bool_success() -> None:
    """Test CommandResult is truthy on success."""
    result = CommandResult(exit_code=0)
    assert result
    assert bool(result) is True


def test_bool_failure() -> None:
    """Test CommandResult is falsy on failure."""
    result = CommandResult(exit_code=1)
    assert not result
    assert bool(result) is False


def test_default_values() -> None:
    """Test CommandResult default values."""
    result = CommandResult()
    assert result.stdout == ""
    assert result.stderr == ""
    assert result.exit_code == 0


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-vv"])


@pytest.fixture
def ran(store: CommandStore) -> list[str]:
    """Texts the `mark` command ran with."""
    texts: list[str] = []

    async def mark(ctx: CommandContext[None], text: str) -> CommandResult:
        texts.append(text)
        return CommandResult(stdout=f"{text}\n", exit_code=1 if text == "bad" else 0)

    store.register_command(Command(mark, name="mark"))
    return texts


@pytest.mark.parametrize(
    "line",
    [
        "(mark a) && mark b",
        "{ mark a; } && mark b",
        "if mark a; then mark c; fi && mark b",
        "mark a && (mark b)",
        "(mark a) || mark b",
        "(mark a) | cat",
        "mark a && { mark b; } | cat",
        "mark a\n(mark b)",
    ],
)
async def test_compound_commands_reject_the_whole_line(
    store: CommandStore, ran: list[str], line: str
) -> None:
    result = await store.execute_shell(line, store.create_context(None))
    assert ran == []
    assert result.exit_code == 1
    assert "not supported" in result.stderr


@pytest.mark.parametrize(
    ("line", "expected", "exit_code"),
    [
        ("! mark ok && mark b", ["ok"], 1),
        ("! mark bad && mark b", ["bad", "b"], 0),
        ("! mark ok || mark b", ["ok", "b"], 0),
        ("! mark ok | mark bad", ["ok", "bad"], 0),
        ("! ! mark ok", ["ok"], 0),
    ],
)
async def test_negation(
    store: CommandStore, ran: list[str], line: str, expected: list[str], exit_code: int
) -> None:
    result = await store.execute_shell(line, store.create_context(None))
    assert ran == expected
    assert result.exit_code == exit_code


async def test_lines_add_up(store: CommandStore) -> None:
    ctx = store.create_context(None)
    result = await store.execute_shell("echo a\n\n# comment\necho b; echo c", ctx)
    assert (result.stdout, result.exit_code) == ("a\nb\nc\n", 0)
    result = await store.execute_shell("nope\necho ok", ctx)
    assert (result.stdout, result.exit_code) == ("ok\n", 0)
    assert "Unknown command: nope" in result.stderr
    assert (await store.execute_shell("echo ok\nnope", ctx)).exit_code == 127  # noqa: PLR2004


@pytest.mark.parametrize("line", ["", "  ", "\n", "# note", "# a\n  # b\n"])
async def test_nothing_to_run(store: CommandStore, line: str) -> None:
    result = await store.execute_shell(line, store.create_context(None))
    assert result == CommandResult()


@pytest.mark.parametrize("line", ["echo $((1+2))", "case a in b) echo c;; esac"])
async def test_unsupported_syntax_is_an_error_result(store: CommandStore, line: str) -> None:
    result = await store.execute_shell(line, store.create_context(None))
    assert result.exit_code == 1
    assert "not supported" in result.stderr


@pytest.mark.parametrize(
    ("line", "stdout", "stderr"),
    [
        ("exit", "", ""),
        ("exit ; echo after", "", ""),
        ("exit || echo after", "", ""),
        ("exit\necho after", "", ""),
        ("echo a\necho b ; echo c && exit ; echo after", "a\nb\nc\n", ""),
        ("nope ; nope | exit", "", "Unknown command: nopeUnknown command: nope"),
        ("echo a | exit", "", ""),
    ],
)
async def test_exit_ends_the_line(line: str, stdout: str, stderr: str) -> None:
    store = CommandStore()
    store.register_builtin_commands()
    store.register_command(EchoCommand)
    with pytest.raises(ExitCommandError) as caught:
        await store.execute_shell(line, store.create_context(None))
    assert caught.value.result == CommandResult(stdout=stdout, stderr=stderr)


@pytest.mark.parametrize("line", ["\\", "$\\", "echo ` `||echo b"])
async def test_a_line_the_parser_fails_for(line: str) -> None:
    store = CommandStore()
    store.register_command(EchoCommand)
    result = await store.execute_shell(line, store.create_context(None))
    assert result.exit_code == 1
    assert result.stderr
    assert result.stdout == ""


async def test_shell_records_history_and_emits_events_per_stage(store: CommandStore) -> None:
    """execute_shell records the line in history and emits one event per executed stage."""
    events: list[CommandExecutedEvent] = []
    store.command_executed.connect(events.append)
    ctx = store.create_context(None)

    line = "echo hello | cat && false && echo skipped"
    result = await store.execute_shell(line, ctx)

    assert result.exit_code == 1
    assert store.get_history() == [line]
    assert [e.command for e in events] == ["echo hello", "cat", "false"]
    assert all(e.success is True for e in events)

    # Empty / comment-only lines don't pollute history
    await store.execute_shell("# just a comment", ctx)
    assert store.get_history() == [line]


async def test_shell_unknown_command_emits_failure_event(store: CommandStore) -> None:
    """Unknown commands in execute_shell emit a failure event and keep exit code 127."""
    events: list[CommandExecutedEvent] = []
    store.command_executed.connect(events.append)
    ctx = store.create_context(None)

    result = await store.execute_shell("nope", ctx)

    assert result.exit_code == 127  # noqa: PLR2004
    assert len(events) == 1
    assert events[0].command == "nope"
    assert events[0].success is False
    assert isinstance(events[0].error, CommandError)


async def test_shell_handles_help_flag(store: CommandStore) -> None:
    """--help in execute_shell prints command help instead of running the command."""
    output: list[str] = []
    events: list[CommandExecutedEvent] = []
    store.command_executed.connect(events.append)
    ctx = store.create_context(None, output_writer=output.append)

    result = await store.execute_shell("echo --help", ctx)

    assert result == CommandResult()
    assert any("Command: /echo" in msg for msg in output)
    assert [e.command for e in events] == ["echo --help"]
    assert events[0].success is True
