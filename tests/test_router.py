"""Tests for command routing system."""

from dataclasses import dataclass
from typing import Any, Literal
from unittest.mock import MagicMock

from prompt_toolkit.document import Document
import pytest

from slashed.base import CommandContext, OutputWriter
from slashed.commands import SlashedCommand
from slashed.completers import CallbackCompleter
from slashed.completion import CompletionContext
from slashed.exceptions import CommandError
from slashed.router import CommandRouter
from slashed.store import CommandStore


@dataclass
class GlobalContext:
    """Test global context."""

    env: str


@dataclass
class DbContext:
    """Test database context."""

    connection: str
    timeout: int


@dataclass
class FsContext:
    """Test filesystem context."""

    base_path: str
    mode: Literal["read", "write"] = "read"


class _TestOutputWriter(OutputWriter):
    """Output writer that collects messages for testing."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    async def print(self, message: str) -> None:
        """Store message for later verification."""
        self.messages.append(message)


class _TestCommand(SlashedCommand):
    """Test command that works with any context."""

    name = "test"
    category = "test"

    async def execute_command(self, ctx: CommandContext[GlobalContext | DbContext]):
        """Execute test command."""
        await ctx.print("Test command executed")


class DbCommand(SlashedCommand):
    """Test command that requires database context."""

    name = "query"
    category = "database"

    async def execute_command(self, ctx: CommandContext[DbContext], query: str):
        """Execute database query."""
        # Remove quotes from query to match assertion
        query = query.strip("'")
        await ctx.print(f"Query executed: {query}")


class FsCommand(SlashedCommand):
    """Test command that requires filesystem context."""

    name = "list"
    category = "filesystem"

    async def execute_command(self, ctx: CommandContext[FsContext], path: str = "."):
        """Execute filesystem listing."""
        await ctx.print(f"Listing {path} in {ctx.get_data().mode} mode")


@pytest.fixture
async def router() -> CommandRouter[GlobalContext, DbContext | FsContext]:
    """Create test router with commands and contexts."""
    store = CommandStore()

    # Remove constructor to avoid pytest warning
    test_cmd = _TestCommand()
    test_cmd._help_text = None
    store.register_command(test_cmd)

    db_cmd = DbCommand()
    db_cmd._help_text = None
    store.register_command(db_cmd)

    fs_cmd = FsCommand()
    fs_cmd._help_text = None
    store.register_command(fs_cmd)

    global_ctx = GlobalContext(env="test")
    router: CommandRouter[GlobalContext, DbContext | FsContext] = CommandRouter(global_ctx, store)

    # Add routes with strict permissions
    router.add_route(
        "db",
        DbContext(connection="test:///db", timeout=30),
        "Database operations",
        allowed_commands={"query"},  # Only allow query command
    )
    router.add_route(
        "fs",
        FsContext(base_path="/test"),
        "Filesystem operations",
    )

    return router


class TestBasicRouting:
    """Test basic routing functionality."""

    def test_add_route(self, router: CommandRouter):
        """Test adding routes."""
        # Adding duplicate route should fail
        ctx = DbContext(connection="other", timeout=10)
        with pytest.raises(ValueError, match="Route 'db' already exists"):
            router.add_route("db", ctx, "Other DB")

    def test_list_routes(self, router: CommandRouter):
        """Test listing routes."""
        routes = router.list_routes()
        assert len(routes) == 2  # noqa: PLR2004
        assert routes[0].prefix == "db"
        assert routes[1].prefix == "fs"
        assert not routes[0].active
        assert not routes[1].active

        # Set active context
        router.set_active_context(router._routes["db"].context)
        routes = router.list_routes()
        assert routes[0].active
        assert not routes[1].active

    async def test_show_routes(self, router: CommandRouter):
        """Test showing routes."""
        output = _TestOutputWriter()
        await router.show_routes(output)
        assert len(output.messages) == 3  # Header + 2 routes  # noqa: PLR2004
        assert "@db:" in output.messages[1]
        assert "@fs:" in output.messages[2]


class TestRouteExecution:
    """Test command execution through routes."""

    async def test_global_execution(self, router: CommandRouter):
        """Test executing commands with global context."""
        output = _TestOutputWriter()

        # Execute global command
        await router.execute("test", output)
        assert output.messages == ["Test command executed"]

        # Global command with @ prefix should fail
        with pytest.raises(CommandError, match="Routing prefix not allowed"):
            await router.execute_global("@db test", output)

    async def test_routed_execution(self, router: CommandRouter):
        """Test executing commands through routes."""
        output = _TestOutputWriter()

        # Execute DB command through route
        await router.execute("@db query 'SELECT 1'", output)
        assert output.messages == ["Query executed: SELECT 1"]

        output.messages.clear()
        # Execute FS command through route
        await router.execute("@fs list /tmp", output)
        assert output.messages == ["Listing /tmp in read mode"]

        # Missing route prefix should fail
        with pytest.raises(CommandError, match="Missing route prefix"):
            await router.execute_routed("query 'SELECT 1'", output)

        # Unknown route should fail
        with pytest.raises(CommandError, match="Unknown route: unknown"):
            await router.execute("@unknown test", output)

        # Command not in allowed_commands should fail
        with pytest.raises(CommandError, match="Command 'test' not allowed"):
            await router.execute("@db test", output)


class TestContextSwitching:
    """Test context switching functionality."""

    async def test_active_context(self, router: CommandRouter):
        """Test setting and using active context."""
        output = _TestOutputWriter()

        # Initially uses global context
        await router.execute("test", output)
        assert output.messages == ["Test command executed"]

        output.messages.clear()
        # Set DB context as active
        db_ctx = router._routes["db"].context
        router.set_active_context(db_ctx)

        # Now uses DB context for unrouted commands
        await router.execute("query 'SELECT 1'", output)
        assert output.messages == ["Query executed: SELECT 1"]

    async def test_temporary_context(self, router: CommandRouter):
        """Test temporary context switching."""
        output = _TestOutputWriter()

        # Use DB context temporarily
        db_ctx = router._routes["db"].context
        with router.temporary_context(db_ctx):
            await router.execute("query 'SELECT 1'", output)
            assert output.messages == ["Query executed: SELECT 1"]

        output.messages.clear()
        # Should revert to global context
        await router.execute("test", output)
        assert output.messages == ["Test command executed"]


class TestCompletion:
    """Test command completion with routing."""

    @pytest.mark.asyncio  # Add this if not already present
    async def test_route_completion(self, router: CommandRouter):
        """Test completing route prefixes."""
        doc = MagicMock()
        doc.text = "@"
        doc.cursor_position = 1
        doc.get_word_before_cursor.return_value = "@"
        context: CompletionContext[Any] = CompletionContext(doc)

        store_ctx: CommandContext[Any] = router.commands.create_context(
            router.global_context,
            output_writer=_TestOutputWriter(),
        )
        context._command_context = store_ctx

        # Use list comprehension with async for
        completions = [item async for item in router.get_completions(context)]
        assert len(completions) == 2  # noqa: PLR2004
        assert any(c.text == "@db" for c in completions)
        assert any(c.text == "@fs" for c in completions)

        # Test partial prefix
        doc.text = "@d"
        doc.cursor_position = 2
        doc.get_word_before_cursor.return_value = "@d"
        context = CompletionContext[Any](doc)
        context._command_context = store_ctx

        completions = [item async for item in router.get_completions(context)]
        assert len(completions) == 1
        assert completions[0].text == "@db"

    async def test_command_completion(self, router: CommandRouter):
        """Test completing commands with routing."""
        doc = MagicMock()
        doc.text = "@db "
        doc.cursor_position = len("@db ")
        doc.get_word_before_cursor.return_value = ""
        context: CompletionContext[Any] = CompletionContext(doc)

        store_ctx: CommandContext[Any] = router.commands.create_context(
            router._routes["db"].context,
            output_writer=_TestOutputWriter(),
        )
        context._command_context = store_ctx

        # Use list comprehension with async for
        completions = [item async for item in router.get_completions(context)]
        assert any(c.text == "query" for c in completions)

        # Test completing global commands
        doc.text = "t"
        doc.cursor_position = 1
        doc.get_word_before_cursor.return_value = "t"
        context = CompletionContext[Any](doc)

        store_ctx = router.commands.create_context(
            router.global_context,
            output_writer=_TestOutputWriter(),
        )
        context._command_context = store_ctx

        completions = [item async for item in router.get_completions(context)]
        assert any(c.text == "test" for c in completions)


async def test_argument_completion(router: CommandRouter[GlobalContext, DbContext | FsContext]):
    """After its name, a command's completer is asked, with the context it would run with."""
    pytest.importorskip("prompt_toolkit")
    from prompt_toolkit.document import Document

    def complete(context: CompletionContext[Any]) -> list[str]:
        env = type(context.command_context.data).__name__
        found = [f"{context.command_name}-{context.arg_position}-{env}", "@home", "users"]
        return [text for text in found if text.startswith(context.current_word)]

    completer = CallbackCompleter(complete)
    for name in ("open", "open-all", "select"):
        router.commands.add_command(name, lambda: None, completer=completer)
    router.add_route("db2", DbContext("test:///db2", 30), allowed_commands={"open", "select"})
    router.add_route("all", FsContext("/data"))

    async def texts(line: str, cursor: int | None = None) -> list[str]:
        document = Document(line, cursor_position=cursor)
        context = CompletionContext[Any](document, router.commands.create_context(None))
        return [item.text async for item in router.get_completions(context)]

    assert await texts("@db2 ") == ["open", "select"]
    assert await texts("@db2 open") == ["open"]
    assert await texts("@db2 open ") == ["open-0-DbContext", "@home", "users"]
    assert await texts("@db2 open us") == ["users"]
    assert await texts("@db2 open us", cursor=8) == ["open"]
    assert await texts("@db2  open users ") == ["open-1-DbContext", "@home", "users"]
    assert await texts("@db2 open @h") == ["@home"]
    assert await texts("@all open-all ") == ["open-all-0-FsContext", "@home", "users"]
    assert await texts("open-all ") == ["open-all-0-GlobalContext", "@home", "users"]
    assert await texts("open-") == ["open-all"]
    # Commands the router doesn't run
    assert await texts("@db2 open-all ") == []
    assert await texts("@unknown open ") == []
    assert await texts("select ") == []
    assert await texts("missing ") == []
    with router.temporary_context(router._routes["db2"].context):
        assert await texts("select us") == ["users"]
        assert await texts("select ") == ["select-0-DbContext", "@home", "users"]


class TestErrorHandling:
    """Test error handling in router."""

    async def test_parse_errors(self, router: CommandRouter):
        """Test command parsing errors."""
        output = _TestOutputWriter()

        with pytest.raises(CommandError, match="Missing command after route"):
            await router.execute("@db", output)

        with pytest.raises(CommandError, match="Unknown route"):
            await router.execute("@unknown test", output)

    async def test_execution_errors(self, router: CommandRouter):
        """Test command execution errors."""
        output = _TestOutputWriter()

        # Try executing DB command without route or active context
        with pytest.raises(CommandError, match="Command 'query' requires a route prefix"):
            await router.execute("query 'SELECT 1'", output)

        # Try executing command that exists but isn't in allowed_commands for DB route
        with pytest.raises(CommandError, match="Command 'test' not allowed"):
            await router.execute("@db test", output)

        # Try executing unknown command
        with pytest.raises(CommandError, match="Unknown command: nonexistent"):
            await router.execute("nonexistent", output)

        # Try executing route-only command in global context (without active DB context)
        with pytest.raises(CommandError, match="Command 'query' requires a route prefix"):
            await router.execute_global("query 'SELECT 1'", output)

        # Set DB context active and try global execution - should still fail
        router.set_active_context(router._routes["db"].context)
        with pytest.raises(CommandError):
            await router.execute_global("query 'SELECT 1'", output)


@pytest.mark.parametrize("line", ["", "   "])
async def test_blank_input_raises_command_error(
    router: CommandRouter[GlobalContext, DbContext | FsContext], line: str
):
    output = _TestOutputWriter()
    with pytest.raises(CommandError, match="Empty command"):
        await router.execute(line, output)
    with pytest.raises(CommandError, match="Empty command"):
        await router.execute_global(line, output)


@pytest.mark.parametrize("line", ["@db", "@db ", "@db   "])
async def test_route_prefix_without_command_raises_command_error(
    router: CommandRouter[GlobalContext, DbContext | FsContext], line: str
):
    output = _TestOutputWriter()
    with pytest.raises(CommandError, match="Missing command after route prefix"):
        await router.execute(line, output)
    with pytest.raises(CommandError, match="Missing command after route prefix"):
        await router.execute_routed(line, output)


@pytest.mark.parametrize("line", ["'query' x", r"qu\ery x", 'qu""ery x'])
async def test_quoted_command_name_is_checked(
    router: CommandRouter[GlobalContext, DbContext | FsContext], line: str
):
    """The command name is read like the store does, quotes don't change it."""
    output = _TestOutputWriter()
    for execute in (router.execute, router.execute_global):
        with pytest.raises(CommandError, match="Command 'query' requires a route prefix"):
            await execute(line, output)
    with pytest.raises(CommandError, match="Command 'test' not allowed"):
        await router.execute("@db 'test'", output)
    assert output.messages == []
    await router.execute(f"@db {line}", output)
    assert len(output.messages) == 1


async def test_empty_allowed_commands_allows_nothing(
    router: CommandRouter[GlobalContext, DbContext | FsContext],
):
    router.add_route("locked", FsContext(base_path="/locked"), allowed_commands=set())
    output = _TestOutputWriter()
    assert not router._routes["locked"].can_execute("test")
    with pytest.raises(CommandError, match="Command 'test' not allowed for route @locked"):
        await router.execute("@locked test", output)
    with router.temporary_context(FsContext(base_path="/locked")):
        assert router._parse_route_internal("test").context is router.global_context
    document = MagicMock(text="@locked te", current_line="@locked te", cursor_position=10)
    document.get_word_before_cursor.return_value = "te"
    context = CompletionContext[Any](document, router.commands.create_context(None))
    assert [item.text async for item in router.get_completions(context)] == []


async def test_active_route_context_is_only_used_for_allowed_commands(
    router: CommandRouter[GlobalContext, DbContext | FsContext],
):
    """Commands the route doesn't allow stay usable, with the global context."""
    used: list[object] = []

    async def spy(ctx: CommandContext[Any]) -> None:
        used.append(ctx.data)

    router.commands.add_command("spy", spy)
    router.commands.add_command("query2", spy)
    db_context = DbContext(connection="test:///db2", timeout=30)
    router.add_route("db2", db_context, allowed_commands={"query2"})
    output = _TestOutputWriter()
    with router.temporary_context(db_context):
        await router.execute("query2", output)
        await router.execute("spy", output)
        with pytest.raises(CommandError, match="Command 'query' requires a route prefix"):
            await router.execute("query x", output)
    other = FsContext(base_path="/no-route")
    with router.temporary_context(other):
        await router.execute("spy", output)
    assert used == [db_context, router.global_context, other]


@pytest.mark.parametrize("make", [dict, list], ids=["dict", "list"])
async def test_empty_active_context_is_used(make: type[dict[str, Any] | list[Any]]):
    """An empty context is a context: only without one, commands get the global context."""
    used: list[object] = []

    async def spy(ctx: CommandContext[Any]) -> None:
        used.append(ctx.data)

    store = CommandStore()
    store.add_command("spy", spy)
    store.add_command("set", spy)
    global_context, route_context, session = make(), make(), make()
    router = CommandRouter[Any, Any](global_context, store)
    router.add_route("vars", route_context, allowed_commands={"set"})
    output = _TestOutputWriter()

    router.set_active_context(session)
    await router.execute("spy", output)
    # An equal context is not that of the route
    with pytest.raises(CommandError, match="Command 'set' requires a route prefix"):
        await router.execute("set", output)
    assert [route.active for route in router.list_routes()] == [False]
    with router.temporary_context(route_context):
        await router.execute("set", output)
        await router.execute("spy", output)
        assert [route.active for route in router.list_routes()] == [True]
    router.set_active_context(None)
    await router.execute("spy", output)

    expected = [session, route_context, global_context, global_context]
    assert [id(context) for context in used] == [id(context) for context in expected]


async def test_completers_get_an_empty_active_context():
    used: list[object] = []

    async def complete(context: CompletionContext[Any]) -> list[str]:
        used.append(context.command_context.data)
        return []

    store = CommandStore()
    store.add_command("spy", lambda: None, completer=CallbackCompleter(complete))
    router = CommandRouter[Any, Any]({"env": "global"}, store)
    session: dict[str, Any] = {}
    router.set_active_context(session)
    for line in ("spy", "spy "):
        context = CompletionContext[Any](Document(line), store.create_context(None))
        assert [item.kind async for item in router.get_completions(context)] in ([], ["command"])
    assert used
    assert all(data is session for data in used)


async def test_active_route_is_the_one_with_the_context(
    router: CommandRouter[GlobalContext, DbContext | FsContext],
):
    """If the contexts of two routes are equal, the allow-list of the active one counts."""
    first, second = (FsContext(base_path="/data") for _ in range(2))
    router.add_route("first", first, allowed_commands={"read"})
    router.add_route("second", second, allowed_commands={"test"})
    with router.temporary_context(second):
        assert router._parse_route_internal("test").context is second
        with pytest.raises(CommandError, match="Command 'read' requires a route prefix"):
            router._parse_route_internal("read")


async def test_equal_active_dict_belongs_to_the_route():
    """An app may build the context again: the allow-list still counts."""
    used: list[object] = []

    async def spy(ctx: CommandContext[Any]) -> None:
        used.append(ctx.data)

    store = CommandStore()
    store.add_command("read", spy)
    store.add_command("drop", spy)
    router = CommandRouter[Any, Any]({"env": "global"}, store)
    router.add_route("db", {"conn": "x"}, allowed_commands={"read"})
    output = _TestOutputWriter()
    with router.temporary_context({"conn": "x"}):
        assert [route.active for route in router.list_routes()] == [True]
        await router.execute("read", output)
        await router.execute("drop", output)
    assert used == [{"conn": "x"}, {"env": "global"}]
