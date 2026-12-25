"""Command routing system."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from slashed.base import split_words
from slashed.completion import CompletionContext, CompletionItem
from slashed.exceptions import CommandError
from slashed.log import get_logger


if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator

    from slashed.base import OutputWriter
    from slashed.store import CommandStore

logger = get_logger(__name__)


@dataclass
class Route[TContext]:
    """Route configuration."""

    prefix: str
    """Route prefix without @ symbol"""

    context: TContext
    """Context for this route"""

    description: str
    """Route description"""

    allowed_commands: set[str] | None = None
    """Optional set of allowed commands for this route"""

    def can_execute(self, command: str) -> bool:
        """Check if command is allowed for this route.

        Args:
            command: Command name to check

        Returns:
            True if command is allowed, False otherwise
        """
        return not self.allowed_commands or command in self.allowed_commands


@dataclass
class RouteInfo:
    """Information about a route for display."""

    prefix: str
    description: str
    active: bool


@dataclass
class ParsedRoute[TContext]:
    """Parsed routing information."""

    context: TContext
    command: str
    route: Route[TContext] | None = None


class CommandRouter[TGlobalContext, TRouteContext]:
    """Generic command router supporting context-based routing.

    Type Parameters:
        TGlobalContext: Type of the global context
        TRouteContext: Type of route-specific contexts

    Example:
        ```python
        router = CommandRouter(global_context, command_store)
        router.add_route("db", db_context, "Database commands")
        router.add_route("fs", fs_context, "Filesystem operations")

        # Execute with routing
        await router.execute("@db list-tables", output)
        await router.execute("@fs list-files", output)

        # Execute with default context
        await router.execute("help", output)
        ```
    """

    def __init__(
        self,
        global_context: TGlobalContext,
        commands: CommandStore,
    ) -> None:
        """Initialize router.

        Args:
            global_context: Default context for unrouted commands
            commands: Command store for execution
        """
        self.global_context = global_context
        self.commands = commands
        self._default_context: TRouteContext | None = None
        self._routes: dict[str, Route[TRouteContext]] = {}
        # Per task / thread, so concurrent temporary_context blocks don't see each other.
        self._temporary_context: ContextVar[tuple[TRouteContext] | None] = ContextVar(
            f"slashed_router_context_{id(self)}", default=None
        )

    @property
    def _active_context(self) -> TRouteContext | None:
        if (temporary := self._temporary_context.get()) is not None:
            return temporary[0]
        return self._default_context

    def add_route(
        self,
        prefix: str,
        context: TRouteContext,
        description: str = "",
        allowed_commands: set[str] | None = None,
    ) -> None:
        """Add a routable context.

        Args:
            prefix: Route prefix (without @)
            context: Context for this route
            description: Route description
            allowed_commands: Optional set of allowed command names

        Raises:
            ValueError: If route prefix already exists
        """
        if prefix in self._routes:
            msg = f"Route '{prefix}' already exists"
            raise ValueError(msg)

        route = Route(
            prefix=prefix,
            context=context,
            description=description,
            allowed_commands=allowed_commands,
        )
        self._routes[prefix] = route
        logger.debug("Added route: %s (%s)", prefix, description)

    def set_active_context(self, context: TRouteContext | None) -> None:
        """Set default context for unrouted commands.

        Args:
            context: Context to set as active, or None to use global
        """
        self._default_context = context

    @contextmanager
    def temporary_context(self, context: TRouteContext) -> Generator[None]:
        """Temporarily switch context.

        Args:
            context: Context to use temporarily

        Example:
            ```python
            with router.temporary_context(db_context):
                await router.execute("list-tables", output)
            ```
        """
        token = self._temporary_context.set((context,))
        try:
            yield
        finally:
            self._temporary_context.reset(token)

    def list_routes(self) -> list[RouteInfo]:
        """List available routes with descriptions.

        Returns:
            List of route information
        """
        return [
            RouteInfo(
                prefix=route.prefix,
                description=route.description,
                active=route.context == self._active_context,
            )
            for route in self._routes.values()
        ]

    async def show_routes(self, output: OutputWriter) -> None:
        """Display available routes.

        Args:
            output: Output writer to use
        """
        await output.print("\nAvailable routes:")
        for route in self._routes.values():
            active = " (active)" if route.context == self._active_context else ""
            await output.print(f"@{route.prefix}: {route.description}{active}")

    def _parse_route_internal(self, command: str) -> ParsedRoute[TGlobalContext | TRouteContext]:
        """Internal method for initial route parsing."""
        if not command.startswith("@"):
            # No route - check if command is restricted to a route
            words = split_words(command)
            if not words:
                msg = "Empty command"
                raise CommandError(msg)
            command_name = words[0]

            # If we have an active context, check if it matches any route context
            if self._active_context:
                for route in self._routes.values():
                    if route.context == self._active_context:
                        # We're in the right context,
                        # allow the command if it's in allowed_commands
                        if not route.allowed_commands or command_name in route.allowed_commands:
                            return ParsedRoute[TGlobalContext | TRouteContext](
                                context=self._active_context,
                                command=command,
                            )
                        break  # Found matching route but command not allowed

            # No matching active context, check if command is restricted
            for route in self._routes.values():
                if route.allowed_commands and command_name in route.allowed_commands:
                    # Command is restricted to a route but no route specified
                    msg = f"Command '{command_name}' requires a route prefix"
                    raise CommandError(msg)

            return ParsedRoute[TGlobalContext | TRouteContext](
                context=self._active_context or self.global_context,
                command=command,
            )

        prefix, _, rest = command.partition(" ")
        route_name = prefix.lstrip("@")
        rest_words = split_words(rest) if rest.strip() else []

        if not rest_words:
            msg = "Missing command after route prefix"
            raise CommandError(msg)

        if route_name not in self._routes:
            msg = f"Unknown route: {route_name}"
            raise CommandError(msg)

        route = self._routes[route_name]
        command_name = rest_words[0]

        if not route.can_execute(command_name):
            msg = f"Command '{command_name}' not allowed for route @{route_name}"
            raise CommandError(msg)

        unified_route: Route[TGlobalContext | TRouteContext] = route  # type: ignore
        return ParsedRoute[TGlobalContext | TRouteContext](
            context=route.context,
            command=rest,
            route=unified_route,
        )

    def parse_global_command(self, command: str) -> ParsedRoute[TGlobalContext]:
        """Parse a command using global context.

        Args:
            command: Command string without routing prefix

        Returns:
            Parsed route with global context

        Raises:
            CommandError: If command uses routing prefix
        """
        if command.startswith("@"):
            msg = "Routing prefix not allowed for global commands"
            raise CommandError(msg)

        # Check if command is restricted to a route
        words = split_words(command)
        if not words:
            msg = "Empty command"
            raise CommandError(msg)
        command_name = words[0]
        for route in self._routes.values():
            if route.allowed_commands and command_name in route.allowed_commands:
                # Command is restricted to a route but no route specified
                msg = f"Command '{command_name}' requires a route prefix"
                raise CommandError(msg)

        return ParsedRoute(context=self.global_context, command=command)

    def parse_routed_command(self, command: str) -> ParsedRoute[TRouteContext]:
        """Parse a command with routing prefix.

        Args:
            command: Command string with @prefix

        Returns:
            Parsed route with route-specific context

        Raises:
            CommandError: If command doesn't use routing or route is invalid
        """
        if not command.startswith("@"):
            msg = "Missing route prefix"
            raise CommandError(msg)

        # With a prefix, the context is always that of the route
        parsed: ParsedRoute[Any] = self._parse_route_internal(command)
        return parsed

    async def execute(
        self,
        command: str,
        output: OutputWriter,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Execute command with appropriate context."""
        parsed = self._parse_route_internal(command)
        ctx = self.commands.create_context(
            parsed.context,
            output_writer=output,
            metadata=metadata,
        )
        await self.commands.execute_command(parsed.command, ctx)

    async def execute_global(
        self,
        command: str,
        output: OutputWriter,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Execute command with global context."""
        parsed = self.parse_global_command(command)
        ctx = self.commands.create_context(
            parsed.context,
            output_writer=output,
            metadata=metadata,
        )
        await self.commands.execute_command(parsed.command, ctx)

    async def execute_routed(
        self,
        command: str,
        output: OutputWriter,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Execute command with route-specific context."""
        parsed = self.parse_routed_command(command)
        ctx = self.commands.create_context(
            parsed.context,
            output_writer=output,
            metadata=metadata,
        )
        await self.commands.execute_command(parsed.command, ctx)

    async def _complete_arguments(
        self,
        prefix: str,
        context: CompletionContext[Any],
    ) -> AsyncIterator[CompletionItem]:
        """Get the completions of a command's own completer.

        Args:
            prefix: The route prefix the line starts with (`@db`), empty without one
            context: Context of the whole line, up to the cursor

        Raises:
            CommandError: If the router doesn't run the command
        """
        from prompt_toolkit.document import Document

        line = context._document.text[: context._document.cursor_position].lstrip()
        line = line[len(prefix) :].lstrip()
        name = line.split(maxsplit=1)[0]
        # The context the command would run with
        parsed = self._parse_route_internal(f"{prefix} {name}".lstrip())
        command = self.commands.get_command(name)
        if command is None or (completer := command.get_completer()) is None:
            return
        command_context = self.commands.create_context(
            parsed.context,
            output_writer=context.command_context.output,
        )
        # Without the route, so that the arguments have the positions the command knows
        document = Document(f"/{line}", cursor_position=len(line) + 1)
        async for item in completer.get_completions(CompletionContext(document, command_context)):
            yield item

    async def get_completions(
        self,
        context: CompletionContext[Any],
    ) -> AsyncIterator[CompletionItem]:
        """Get completions including route prefixes."""
        word = context.current_word
        text = context._document.text[: context._document.cursor_position].lstrip()
        parts = text.split()

        # Complete route prefixes
        if word.startswith("@") and len(parts) == 1:
            prefix = word[1:]
            for route in self._routes.values():
                if route.prefix.startswith(prefix):
                    yield CompletionItem(
                        text=f"@{route.prefix}",
                        metadata=route.description,
                        kind="route",
                    )
            return

        # Get route-specific completions
        try:
            # The name of the command is complete after a space: ask its completer
            has_route = bool(parts) and parts[0].startswith("@")
            words = parts[1:] if has_route else parts
            if len(words) > 1 or (words and text[-1].isspace()):
                async for item in self._complete_arguments(parts[0] if has_route else "", context):
                    yield item
            # After a route prefix, only suggest the commands of the route
            elif has_route:
                route_name = parts[0][1:]
                if route_name in self._routes:
                    route = self._routes[route_name]
                    output = (
                        context.command_context.output if context.has_command_context() else None
                    )
                    route_ctx = self.commands.create_context(route.context, output_writer=output)
                    for cmd in self.commands.list_commands(ctx=route_ctx):
                        if route.can_execute(cmd.name) and cmd.name.startswith(word):
                            yield CompletionItem(
                                text=cmd.name,
                                metadata=cmd.description,
                                kind="command",
                            )
            else:
                output = context.command_context.output if context.has_command_context() else None
                active_ctx = self.commands.create_context(
                    self._active_context or self.global_context, output_writer=output
                )
                for cmd in self.commands.list_commands(ctx=active_ctx):
                    # In global context, only show commands not restricted to routes
                    if cmd.name.startswith(word) and not any(
                        route.allowed_commands and cmd.name in route.allowed_commands
                        for route in self._routes.values()
                    ):
                        yield CompletionItem(
                            text=cmd.name,
                            metadata=cmd.description,
                            kind="command",
                        )

        except CommandError:
            # Ignore routing errors during completion
            pass
