"""Command store implementation."""

# PEP 810 (effective on 3.15+): upath pulls in fsspec (~40 ms) and is only used at runtime.
__lazy_modules__ = frozenset({"upath"})

import annotationlib
from importlib import import_module
import inspect
import json
from typing import TYPE_CHECKING, Any, TypeVar

from upath import UPath

from slashed.base import (
    BaseCommand,
    Command,
    CommandContext,
    ExecuteFunc,
    bool_flags,
    split_args,
    split_words,
)
from slashed.builtin import get_system_commands
from slashed.completion import CompletionContext
from slashed.context import ContextRegistry
from slashed.events import CommandExecutedEvent, handle_event
from slashed.exceptions import CommandError
from slashed.log import get_logger
from slashed.output import CallbackOutputWriter, DefaultOutputWriter
from slashed.signals import CommandEvents, Signal


if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from prompt_toolkit.document import Document
    from upath.types import JoinablePathLike

    from slashed.base import CommandResult, OutputWriter
    from slashed.commands import SlashedCommand
    from slashed.completion import CompletionProvider
    from slashed.events import CommandStoreEventHandler


logger = get_logger(__name__)
TCommandFunc = TypeVar("TCommandFunc", bound=ExecuteFunc)


MAX_HISTORY = 1000
"""History entries kept when the history file is compacted on load."""


def _decode_history_line(line: str) -> str:
    """Decode a history line (JSON string; plain text in files written before)."""
    try:
        value = json.loads(line)
    except ValueError:
        return line
    return value if isinstance(value, str) else line


class CommandStore:
    """Central store for command management and history."""

    def __init__(
        self,
        history_file: JoinablePathLike | None = None,
        *,
        event_handler: CommandStoreEventHandler | None = None,
        commands: Sequence[type[SlashedCommand] | BaseCommand] | None = None,
        enable_system_commands: bool = False,
    ) -> None:
        """Initialize command store.

        Args:
            history_file: Optional path to history file
            event_handler: Optional event handler for command execution events
            commands: Optional list of commands to register
            enable_system_commands: Whether to enable system execution commands.
                                  Disabled by default for security.
        """
        self.command_executed = Signal[CommandExecutedEvent[Any]]()
        """Emitted after a command ran, successfully or not."""
        self.output = Signal[str]()
        """Emitted for everything commands print."""
        self.command_events = CommandEvents()
        """Signals for commands being added, removed or replaced."""
        self._commands: dict[str, BaseCommand] = {}
        self._contexts = ContextRegistry()
        self.event_handler = event_handler
        self._command_history: list[str] = []
        self._history_needs_newline = False
        self._history_path = UPath(history_file) if history_file else None
        self._enable_system_commands = enable_system_commands
        self._initialized = False
        if self._history_path:
            self._history_path.parent.mkdir(parents=True, exist_ok=True)
        for cmd in commands or []:
            self.register_command(cmd)

    def _initialize_sync(self) -> None:
        """Initialize the store synchronously."""
        if self._initialized:
            return

        # Load history
        try:
            if self._history_path and self._history_path.exists():
                text = self._history_path.read_text("utf-8")
                self._command_history = [_decode_history_line(i) for i in text.splitlines()]
                self._history_needs_newline = bool(text) and not text.endswith("\n")
                if len(self._command_history) > 2 * MAX_HISTORY:
                    self._command_history = self._command_history[-MAX_HISTORY:]
                    lines = "".join(json.dumps(i) + "\n" for i in self._command_history)
                    self._history_path.write_text(lines, encoding="utf-8")
                    self._history_needs_newline = False
        except Exception:
            logger.exception("Failed to load command history")
            self._command_history = []

        # Register commands
        self.register_builtin_commands()
        self._initialized = True

    async def initialize(self) -> None:
        """Initialize the store (async wrapper for backward compatibility)."""
        self._initialize_sync()

    def add_to_history(self, command: str) -> None:
        """Add command to history."""
        if not command.strip():
            return

        self._command_history.append(command)
        if not self._history_path:
            return
        # One JSON string per line: appending is O(1) and keeps multi-line entries.
        line = json.dumps(command) + "\n"
        if self._history_needs_newline:
            line = "\n" + line
        try:
            try:
                with self._history_path.open("a", encoding="utf-8") as f:
                    f.write(line)
            except NotImplementedError, ValueError:  # filesystems without append mode
                lines = "".join(json.dumps(i) + "\n" for i in self._command_history)
                self._history_path.write_text(lines, encoding="utf-8")
        except Exception:
            # The history file is a convenience: failing to write it must not fail the command
            logger.exception("Failed to write command history")
            return
        self._history_needs_newline = False

    def get_history(self, limit: int | None = None, newest_first: bool = True) -> list[str]:
        """Get command history."""
        history = self._command_history
        if newest_first:
            history = history[::-1]
        return history[:limit] if limit else history

    def create_context[TContextData](
        self,
        data: TContextData | None,
        output_writer: OutputWriter | Callable[..., Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CommandContext[TContextData]:
        """Create a command execution context.

        Args:
            data: Custom context data
            output_writer: Optional custom output writer
            metadata: Additional metadata

        Returns:
            Command execution context
        """
        if callable(output_writer):
            writer: OutputWriter = CallbackOutputWriter(output_writer)
        else:
            writer = output_writer or DefaultOutputWriter()
        meta = metadata or {}
        return CommandContext(output=writer, data=data, command_store=self, metadata=meta)

    def create_completion_context[TContextData](
        self,
        document: Document,
        command_context: CommandContext[TContextData] | None = None,
    ) -> CompletionContext[TContextData]:
        """Create a completion context."""
        return CompletionContext(document, command_context)

    # Context management methods
    def register_context(
        self,
        data: object,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Register a typed context.

        Example:
            ```python
            @dataclass
            class DBContext:
                connection: str
                timeout: int = 30

            store = CommandStore()
            store.register_context(DBContext("mysql://..."))
            ```
        """
        self._contexts.register(data, metadata)

    def get_context[T](self, context_type: type[T]) -> T:
        """Get a typed context.

        Example:
            ```python
            db_ctx = store.get_context(DBContext)
            # db_ctx is properly typed as DBContext
            ```
        """
        return self._contexts.get(context_type)

    def unregister_context(self, context_type: type) -> None:
        """Unregister a context type."""
        self._contexts.unregister(context_type)

    def clear(self) -> None:
        """Clear all commands and contexts from the store."""
        for name in list(self._commands):
            self.unregister_command(name)
        self._contexts = ContextRegistry()
        self._command_history.clear()
        # if self._history_path and self._history_path.exists():
        #     self._history_path.write_text("")
        self._initialized = False

    async def execute_command_auto(
        self,
        command_str: str,
        fallback_context: Any | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Any:
        """Execute command with automatic context matching.

        Args:
            command_str: Command to execute
            fallback_context: Optional context to use if no match found. Commands with
                `ctx: CommandContext[Any]` always get this one.
            metadata: Additional metadata for context, added to the metadata of a
                registered context

        Example:
            ```python
            # Will automatically use DBContext for database commands
            # and UIContext for UI commands
            await store.execute_command_auto("query 'select * from users'")
            ```

        Raises:
            CommandError: If no matching context is found and no fallback provided
        """
        # Only the name: execute_command knows how to parse the arguments
        words = split_words(command_str)
        if not words:
            msg = "Empty command"
            raise CommandError(msg)
        command = self.get_command(words[0])
        if not command:
            msg = f"Unknown command: {words[0]}"
            raise CommandError(msg)

        # Try to find matching context
        if reg := self._contexts.match_command(command):
            meta = {**reg.metadata, **(metadata or {})}
            ctx: CommandContext[Any] = self.create_context(reg.data, metadata=meta)
        elif fallback_context is not None or self._contexts.accepts_any(command):
            ctx = self.create_context(fallback_context, metadata=metadata)
        else:
            msg = f"No matching context found for command {command.name}"
            raise CommandError(msg)

        return await self.execute_command(command_str, ctx)

    def register_command(
        self,
        command: type[SlashedCommand] | BaseCommand,
        *,
        replace: bool = False,
    ) -> None:
        """Register a new command.

        Args:
            command: Command class (SlashedCommand subclass) or command instance
            replace: If True, replace existing command with same name.
                    If False, raise ValueError if command exists.

        Raises:
            ValueError: If command with same name exists and replace=False
        """
        # If given a class, instantiate it
        if isinstance(command, type):
            command = command()

        if not command.is_available():
            return
        old = self._commands.get(command.name)
        if old is not None and not replace:
            msg = f"Command {command.name!r} already registered"
            raise ValueError(msg)
        self._commands[command.name] = command
        if old is None:
            self.command_events.added.emit(command.name, command)
        elif old is not command:
            self.command_events.changed.emit(command.name, old, command)

    def unregister_command(self, name: str) -> None:
        """Remove a command.

        Args:
            name: Name of command to remove
        """
        if (command := self._commands.pop(name, None)) is not None:
            logger.debug("Unregistered command: %s", name)
            self.command_events.removed.emit(name, command)

    def get_command(self, name: str) -> BaseCommand | None:
        """Get command by name.

        Args:
            name: Name of command to get

        Returns:
            Command if found, None otherwise
        """
        return self._commands.get(name)

    def list_commands(
        self,
        category: str | None = None,
        ctx: CommandContext[Any] | None = None,
    ) -> list[BaseCommand]:
        """List all commands, optionally filtered by category and visibility.

        Args:
            category: Optional category to filter by
            ctx: Optional context for visibility filtering

        Returns:
            List of commands
        """
        commands: list[BaseCommand] = list(self._commands.values())
        if category:
            commands = [cmd for cmd in commands if cmd.category == category]
        if ctx is not None:
            commands = [cmd for cmd in commands if cmd.is_visible(ctx)]
        return commands

    def get_categories(self) -> list[str]:
        """Get list of available command categories.

        Returns:
            Sorted list of unique categories
        """
        return sorted({cmd.category for cmd in self._commands.values()})

    def get_commands_by_category(
        self,
        ctx: CommandContext[Any] | None = None,
    ) -> dict[str, list[BaseCommand]]:
        """Get commands grouped by category.

        Args:
            ctx: Optional context for visibility filtering

        Returns:
            Dict mapping categories to lists of commands
        """
        result: dict[str, list[BaseCommand]] = {}
        for cmd in self._commands.values():
            if ctx is not None and not cmd.is_visible(ctx):
                continue
            result.setdefault(cmd.category, []).append(cmd)
        return result

    async def execute_command[TContextData](
        self,
        command_str: str,
        ctx: CommandContext[TContextData],
    ) -> Any:
        """Execute a command from string input.

        Args:
            command_str: Full command string (without leading slash)
            ctx: Command execution context

        Raises:
            CommandError: If command parsing or execution fails
        """
        self.add_to_history(command_str)
        try:
            words = split_words(command_str)
        except CommandError as e:
            await self._emit_executed(command_str, ctx, error=e)
            raise
        return await self._execute_words(command_str, words, ctx)

    async def _execute_words[TContextData](
        self,
        command_str: str,
        words: list[str],
        ctx: CommandContext[TContextData],
        *,
        strict: bool = True,
    ) -> Any:
        """Execute a pre-tokenized command, handling help and execution events."""
        try:
            if not words:
                msg = "Empty command"
                raise CommandError(msg)  # noqa: TRY301

            # Get the command
            command = self.get_command(words[0])
            if not command:
                msg = f"Unknown command: {words[0]}"
                raise CommandError(msg)  # noqa: TRY301
            arg_words = words[1:]
            flag_words = arg_words[: arg_words.index("--")] if "--" in arg_words else arg_words
            if not command.raw_args and "--help" in flag_words and not _takes_help(command):
                # Also a bare `--help` (it takes no value): show the help, don't run.
                result = None
                await ctx.print(_format_help(command))
            else:
                if command.raw_args:
                    args, kwargs = list(arg_words), {}
                else:
                    parsed = split_args(
                        arg_words, strict=strict, flags=bool_flags(command.get_callable())
                    )
                    args, kwargs = parsed.args, parsed.kwargs

                msg = "Executing command: %s (args=%s, kwargs=%s)"
                logger.debug(msg, words[0], args, kwargs)
                # Execute it with all args, letting command handle help if it wants to
                result = await command.execute(ctx, args, kwargs)
        except CommandError as e:
            await self._emit_executed(command_str, ctx, error=e)
            raise
        except Exception as e:
            msg = f"Command execution failed: {e}"
            await self._emit_executed(command_str, ctx, error=e)
            raise CommandError(msg) from e
        # Not in the `try`: an error of an observer is not an error of the command
        await self._emit_executed(command_str, ctx, result=result)
        return result

    async def _emit_executed(
        self,
        command: str,
        ctx: CommandContext[Any],
        *,
        result: Any = None,
        error: Exception | None = None,
    ) -> None:
        """Tell the event handler and the `command_executed` signal about a command."""
        event = CommandExecutedEvent(
            command=command,
            context=ctx,
            success=error is None,
            result=result,
            error=error,
        )
        if self.event_handler:
            await handle_event(self.event_handler, event)
        self.command_executed.emit(event)

    async def execute_command_with_context[T](
        self,
        command_str: str,
        context: T | None = None,
        output_writer: OutputWriter | Callable[..., Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Any:
        """Execute a command with a custom context.

        Args:
            command_str: Command string to execute (without leading slash)
            context: Custom context data
            output_writer: Optional custom output writer
            metadata: Additional metadata
        """
        ctx = self.create_context(
            context,
            output_writer=output_writer,
            metadata=metadata,
        )
        return await self.execute_command(command_str, ctx)

    async def execute_shell[TContextData](
        self,
        command_line: str,
        ctx: CommandContext[TContextData],
    ) -> CommandResult:
        """Execute a shell-like command line with pipes and chaining.

        This method supports bash-like syntax:
        - Pipes: cmd1 | cmd2 | cmd3
        - AND chaining: cmd1 && cmd2 (run cmd2 only if cmd1 succeeds)
        - OR chaining: cmd1 || cmd2 (run cmd2 only if cmd1 fails)
        - Sequential: cmd1 ; cmd2 (run both regardless)

        Args:
            command_line: Full command line (may contain |, &&, ||, ;)
            ctx: Command execution context

        Returns:
            CommandResult with stdout, stderr, and exit_code

        Raises:
            ExitCommandError: If a command asks to exit (`/exit`), like `execute_command`.
                Nothing after it runs; `result` has the output of the commands before it

        Example:
            ```python
            result = await store.execute_shell(
                "cat data.txt | grep error | head -5",
                ctx,
            )
            print(result.stdout)  # First 5 lines containing 'error'
            ```
        """
        from slashed.shell_executor import ShellExecutor

        executor = ShellExecutor(self)
        return await executor.execute(command_line, ctx)

    async def execute_shell_with_context[T](
        self,
        command_line: str,
        context: T | None = None,
        output_writer: OutputWriter | Callable[..., Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CommandResult:
        """Execute a shell-like command line with a custom context.

        Convenience method that creates a context and executes the command line.

        Args:
            command_line: Full command line (may contain |, &&, ||, ;)
            context: Custom context data
            output_writer: Optional custom output writer
            metadata: Additional metadata

        Returns:
            CommandResult with stdout, stderr, and exit_code
        """
        ctx = self.create_context(
            context,
            output_writer=output_writer,
            metadata=metadata,
        )
        return await self.execute_shell(command_line, ctx)

    def register_builtin_commands(self) -> None:
        """Register default system commands.

        Names which are already registered are skipped, an app's own `help` stays.
        """
        from slashed.builtin import get_builtin_commands

        logger.debug("Registering builtin commands")
        commands = get_builtin_commands()
        # System commands only if enabled
        if self._enable_system_commands:
            commands.extend(get_system_commands())
        for command in commands:
            if command.name not in self._commands:
                self.register_command(command)

    def add_command(
        self,
        name: str,
        fn: str | ExecuteFunc,
        *,
        description: str | None = None,
        category: str = "general",
        usage: str | None = None,
        help_text: str | None = None,
        completer: str | CompletionProvider | Callable[[], CompletionProvider] | None = None,
        condition: Callable[[], bool] | None = None,
    ) -> None:
        """Add a command with flexible configuration options.

        Args:
            name: Command name
            fn: Import path (str) or callable for command execution
            description: Command description (defaults to fn's docstring)
            category: Command category
            usage: Optional usage string
            help_text: Optional help text
            completer: Import path, completion provider, or factory callable
            condition: Optional function to check if command is available (once, now)
        """
        # Import fn if string
        if isinstance(fn, str):
            try:
                module_path, attr_name = fn.rsplit(".", 1)
                module = import_module(module_path)
                fn_obj: ExecuteFunc = getattr(module, attr_name)
            except Exception as e:
                msg = f"Failed to import fn function from {fn}: {e}"
                raise ValueError(msg) from e
        else:
            fn_obj = fn
        # Import completer if string
        if isinstance(completer, str):
            try:
                module_path, attr_name = completer.rsplit(".", 1)
                module = import_module(module_path)
                completer_obj = getattr(module, attr_name)
            except Exception as e:
                msg = f"Failed to import completer from {completer}: {e}"
                raise ValueError(msg) from e
        else:
            completer_obj = completer
        # Use docstring as description if not provided
        if description is None and callable(fn_obj):
            description = fn_obj.__doc__ or "No description"

        # Create and register command
        command = Command(
            name=name,
            description=description or "No description",
            execute_func=fn_obj,
            category=category,
            usage=usage,
            help_text=help_text,
            completer=completer_obj,
            condition=condition,
        )
        self.register_command(command)

    def command(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
        category: str = "general",
        usage: str | None = None,
        help_text: str | None = None,
        completer: CompletionProvider | Callable[[], CompletionProvider] | None = None,
        condition: Callable[[], bool] | None = None,
    ) -> Callable[[TCommandFunc], TCommandFunc]:
        """Decorator to register a function as a command.

        Args:
            name: Command name (defaults to function name)
            description: Command description (defaults to function docstring)
            category: Command category
            usage: Optional usage string
            help_text: Optional help text
            completer: Optional completion provider or factory
            condition: Optional function to check if command is available (once, now)

        Example:
            ```python
            @store.command(category="tools")
            async def hello(ctx: CommandContext, name: str = "World"):
                '''Say hello to someone.'''
                await ctx.print(f"Hello {name}!")
            ```
        """

        def decorator(func: TCommandFunc) -> TCommandFunc:
            cmd_name = name or getattr(func, "__name__", "command").replace("_", "-")
            cmd_description = description or func.__doc__ or "No description"
            self.add_command(
                name=cmd_name,
                fn=func,
                description=cmd_description,
                category=category,
                usage=usage,
                help_text=help_text,
                completer=completer,
                condition=condition,
            )
            return func

        return decorator


def _takes_help(command: BaseCommand) -> bool:
    """Whether the command's function has a `help` parameter (gets `--help` itself)."""
    # The user's function, not the generic execute(ctx, args, kwargs) wrapper
    sig = inspect.signature(
        command.get_callable(), annotation_format=annotationlib.Format.FORWARDREF
    )
    return "help" in sig.parameters


def _format_help(command: BaseCommand) -> str:
    """The text `--help` prints for a command."""
    sections = [
        f"Command: /{command.name}",
        f"Category: {command.category}",
        "",
        "Description:",
        command.description,
        "",
    ]
    if command.usage:
        sections.extend(["Usage:", f"/{command.name} {command.usage}", ""])
    if command.help_text:
        sections.extend(["Help:", command.help_text])
    return "\n".join(sections)
