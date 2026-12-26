"""Tests for command execution functionality."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from slashed.base import Command, CommandContext, parse_command, split_words
from slashed.completion import split_typed_line
from slashed.exceptions import CommandError
from slashed.store import CommandStore


if TYPE_CHECKING:
    from slashed.events import CommandExecutedEvent


@dataclass
class _TestData:
    """Test data for command context."""

    value: str = "test"


@pytest.fixture
def store() -> CommandStore:
    """Fixture providing command store."""
    return CommandStore()


@pytest.fixture
def context(store: CommandStore) -> CommandContext[_TestData]:
    """Fixture providing command context."""
    return store.create_context(_TestData())


async def test_command_signals(store: CommandStore, context: CommandContext):
    """Test that command execution emits correct signals."""
    output_messages: list[str] = []
    store.output.connect(output_messages.append)

    executed_events: list[CommandExecutedEvent] = []
    store.command_executed.connect(executed_events.append)

    async def hello(ctx: CommandContext):
        await ctx.print("Hello, World!")

    cmd = Command(name="hello", description="Test command", execute_func=hello)
    store.register_command(cmd)

    # Execute command
    await store.execute_command("hello", context)

    # Check output signal
    assert output_messages == ["Hello, World!"]

    # Check command_executed signal
    assert len(executed_events) == 1
    event = executed_events[0]
    assert event.command == "hello"
    assert event.context == context
    assert event.success


async def test_command_error_signals(store: CommandStore, context: CommandContext):
    """Test signal emission on command error."""
    executed_events: list[CommandExecutedEvent] = []
    store.command_executed.connect(executed_events.append)

    async def failing_cmd(ctx: CommandContext):
        msg = "Command failed"
        raise ValueError(msg)

    cmd = Command(name="fail", description="Test command", execute_func=failing_cmd)
    store.register_command(cmd)

    # Execute command
    with pytest.raises(CommandError):
        await store.execute_command("fail", context)

    # Check command_executed signal
    assert len(executed_events) == 1
    event = executed_events[0]
    assert event.command == "fail"
    assert event.context == context
    assert event.success is False
    assert isinstance(event.error, ValueError)


def test_parse_command():
    """Test command string parsing."""
    # Basic command
    result = parse_command("test")
    assert result.name == "test"
    assert not result.args.args
    assert not result.args.kwargs

    # Command with args
    result = parse_command("test arg1 arg2")
    assert result.name == "test"
    assert result.args.args == ["arg1", "arg2"]
    assert not result.args.kwargs

    # Command with kwargs
    result = parse_command("test --name value")
    assert result.name == "test"
    assert not result.args.args
    assert result.args.kwargs == {"name": "value"}

    # Command with both
    result = parse_command('test arg1 --name "John Doe" arg2')
    assert result.name == "test"
    assert result.args.args == ["arg1", "arg2"]
    assert result.args.kwargs == {"name": "John Doe"}


def test_command_store_operations(store: CommandStore):
    """Test command store registration and retrieval."""

    async def noop(ctx: CommandContext): ...

    cmd = Command(name="test", description="Test command", execute_func=noop)

    # Test registration
    store.register_command(cmd)
    assert store.get_command("test") == cmd

    # Test duplicate registration
    with pytest.raises(ValueError, match="Command 'test' already registered"):
        store.register_command(cmd)

    # Test unregistration
    store.unregister_command("test")
    assert store.get_command("test") is None


def test_parse_command_errors():
    """Test command parsing error cases."""
    # Empty command
    with pytest.raises(CommandError, match="Empty command"):
        parse_command("")

    # Invalid quote
    with pytest.raises(CommandError, match="Invalid command syntax"):
        parse_command('test "unclosed')

    # Missing kwarg value
    with pytest.raises(CommandError, match="Missing value for argument"):
        parse_command("test --name")


async def test_execute_unknown_command(store: CommandStore, context: CommandContext):
    """Test executing non-existent command."""
    with pytest.raises(CommandError, match="Unknown command: unknown"):
        await store.execute_command("unknown", context)


async def test_context_creation(store: CommandStore):
    """Test context creation with typed data."""
    data = _TestData(value="test-value")
    ctx = store.create_context(data)

    # Test context data typing
    assert isinstance(ctx.data, _TestData)
    assert ctx.get_data().value == "test-value"

    # Test signal connection
    output_received: list[str] = []
    store.output.connect(output_received.append)

    await ctx.print("test message")
    assert output_received == ["test message"]


async def test_command_with_method(store: CommandStore, context: CommandContext):
    """Test Command with bound method and arguments."""

    class TestService:
        def __init__(self):
            self.messages = []

        def add_message(self, ctx: CommandContext, message: str, priority: str = "1"):
            """Add a message with priority."""
            self.messages.append({"message": message, "priority": priority})
            return f"Added: {message} (priority: {priority})"

    service = TestService()
    cmd = Command(service.add_message, name="add-msg")
    store.register_command(cmd)

    # Test execution with positional and keyword args
    result = await store.execute_command("add-msg hello --priority 5", context)

    # Verify method was called correctly
    assert len(service.messages) == 1
    assert service.messages[0]["message"] == "hello"
    assert service.messages[0]["priority"] == "5"
    assert result == "Added: hello (priority: 5)"

    # Test auto-generated usage
    assert cmd.usage == "<message> [--priority <value>]"


async def test_command_without_context(store: CommandStore, context: CommandContext):
    """Test Command that doesn't need context."""

    def greet(name: str, greeting: str = "Hello"):
        """Greet someone."""
        return f"{greeting}, {name}!"

    cmd = Command(greet, name="greet")
    store.register_command(cmd)

    result = await store.execute_command("greet World", context)
    assert result == "Hello, World!"

    result = await store.execute_command("greet World --greeting Hi", context)
    assert result == "Hi, World!"

    assert cmd.usage == "<name> [--greeting <value>]"


async def test_command_from_raw(store: CommandStore, context: CommandContext):
    """Test Command.from_raw for traditional (ctx, args, kwargs) signature."""

    async def raw_handler(ctx: CommandContext, args: list[str], kwargs: dict[str, str]) -> str:
        """Handle raw args."""
        name = args[0] if args else "World"
        greeting = kwargs.get("greeting", "Hello")
        return f"{greeting}, {name}!"

    cmd = Command.from_raw(raw_handler, name="raw-greet", usage="<name> --greeting <value>")
    store.register_command(cmd)

    result = await store.execute_command("raw-greet World --greeting Hi", context)
    assert result == "Hi, World!"

    result = await store.execute_command("raw-greet", context)
    assert result == "Hello, World!"


async def test_command_from_raw_sync(store: CommandStore, context: CommandContext):
    """Test Command.from_raw with sync function."""

    def raw_sync(ctx: CommandContext, args: list[str], kwargs: dict[str, str]) -> str:
        """Sync raw handler."""
        return f"Got {len(args)} args and {len(kwargs)} kwargs"

    cmd = Command.from_raw(raw_sync, name="raw-sync")
    store.register_command(cmd)

    result = await store.execute_command("raw-sync a b --x 1", context)
    assert result == "Got 2 args and 1 kwargs"


@pytest.mark.parametrize(
    ("line", "args"),
    [
        ("note don't forget", ["don't", "forget"]),
        ("note what's up?", ["what's", "up?"]),
        ("note the dogs' bowl", ["the", "dogs'", "bowl"]),
        ("note \"it's quoted\" isn't it", ["it's quoted", "isn't", "it"]),
        ("note 'single quoted' text", ["single quoted", "text"]),
        ("note don't worry, it's fine", ["don't", "worry,", "it's", "fine"]),
        ("note the dogs' bowl, the cats' toys", ["the", "dogs'", "bowl,", "the", "cats'", "toys"]),
        ("note 'a b' it's 'c d'", ["a b", "it's", "c d"]),
        ("note 'don't do' it", ["don't do", "it"]),
        (r"note 'it'\''s' ok", ["it's", "ok"]),
        ("note 'a' 'b'", ["a", "b"]),
        ("note x\\ y's 2's", ["x y's", "2's"]),
    ],
)
def test_parse_command_apostrophes_in_text(line: str, args: list[str]):
    # Natural-language arguments with an apostrophe failed: "No closing quotation".
    assert parse_command(line).args.args == args
    # Completions see the same words
    assert [word.text for word in split_typed_line(line)[1:]] == args


def test_quotes_after_other_characters_group_words() -> None:
    line = "note --name='a b' (x='c d') \"it's\"''"
    assert split_words(line) == ["note", "--name=a b", "(x=c d)", "it's"]


async def test_execute_command_with_apostrophe(store: CommandStore, context: CommandContext):
    got: list[tuple[str, ...]] = []

    async def note(ctx: CommandContext, *words: str) -> None:
        got.append(words)

    store.register_command(Command(note, name="note"))
    await store.execute_command("note don't forget", context)
    assert got == [("don't", "forget")]


def test_usage_shows_how_parameters_are_given():
    def build(source: str, *extra: str, out: str, level: int = 1, **options: str) -> None: ...

    expected = "<source> [extra ...] --out <value> [--level <value>] [--name <value> ...]"
    assert Command(build).usage == expected


def test_raw_command_has_no_generated_usage():
    command = Command.from_raw(lambda ctx, args, kwargs: None, name="raw")
    assert not command.usage
    assert command.format_usage() is None
