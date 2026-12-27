"""Textual suggester adapter for Slashed."""

from contextlib import suppress
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar

from textual.app import App
from textual.containers import Container, VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.widgets import Input, Label, Static

from slashed.base import OutputWriter
from slashed.exceptions import ExitCommandError
from slashed.log import get_logger
from slashed.output import Markup
from slashed.store import CommandStore
from slashed.textual_adapter.suggester import SlashedSuggester


if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from textual.dom import DOMNode
    from textual.widget import Widget

    from slashed.base import BaseCommand
    from slashed.commands import SlashedCommand

logger = get_logger(__name__)

_INPUT_ID_ATTR = "__slashed_command_input__"


class TextualOutputWriter(OutputWriter):
    """Output writer that routes messages to bound widgets.

    Supports different widget types:
    - Labels: Direct update of content
    - VerticalScroll/Container: Mount new Label with content
    - Other widgets: Try update() method

    Messages are shown as plain text, `Markup` messages as Textual markup.
    """

    def __init__(self, app: App[Any], widget: Widget | None = None) -> None:
        """Initialize output writer.

        Args:
            app: App with the bound widgets
            widget: Look for them on the screen of this widget first
        """
        self.app = app
        self._widget = widget
        self._bindings: dict[str, str] = {}
        self._default_binding: str | None = None

    def bind(self, output_id: str, widget_query: str, default: bool = False) -> None:
        """Bind an output to a widget.

        Args:
            output_id: ID for this output stream
            widget_query: CSS query to find the target widget
            default: Whether this is the default output for unspecified streams
        """
        self._bindings[output_id] = widget_query
        if default:
            self._default_binding = output_id

    async def print(self, message: str, output_id: str | None = None) -> None:
        """Print message to bound widget.

        Args:
            message: Message to display
            output_id: Optional output stream ID. Uses default if not specified.

        The message is handled differently based on widget type:
        - For containers (VerticalScroll/Container): Mount new Label
        - For Label and other Static widgets: Update content
        - For other widgets: Try update() method

        The widget may be on any open screen: that of the command widget comes first, then
        the default screen, then the others from the top.

        Raises:
            NoMatches: If the widget is on none of them
            ValueError: If no default binding is configured or binding not found
            TypeError: If widget type is not supported
        """
        if output_id is None and self._default_binding is None:
            msg = "No default output binding configured"
            raise ValueError(msg)

        binding = self._bindings.get(
            output_id or self._default_binding,
        )
        if not binding:
            msg = f"No binding found for output: {output_id}"
            raise ValueError(msg)

        # Widgets parse a str as markup, a Content is final.
        content: Any = message  # A rich renderable stays one
        if isinstance(message, Markup):
            content = Content.from_markup(message)
        elif isinstance(message, str):
            content = Content(message)
        widget = self._find(binding)
        if isinstance(widget, VerticalScroll | Container):
            widget.mount(Label(content))
        elif isinstance(widget, Static):
            widget.update(content)
        else:
            try:
                widget.update(message)  # type: ignore
            except AttributeError as e:
                msg = f"Widget {type(widget).__name__} does not support update()"
                raise TypeError(msg) from e

    def _find(self, query: str) -> Widget:
        nodes: list[DOMNode] = [self.app, *reversed(self.app.screen_stack)]
        if self._widget is not None and self._widget.is_attached:
            nodes.insert(0, self._widget.screen)
        for node in nodes[:-1]:
            with suppress(NoMatches):
                return node.query_one(query)
        return nodes[-1].query_one(query)


class SlashedApp[TContext, TResult](App[TResult]):
    """Base app with slash command support.

    This app provides slash command functionality with optional typed context data.
    Commands can access the context data through self.context.get_data().

    Type Parameters:
        TContext: Type of the command context data. When using typed context,
                 access it via self.context.get_data() to get proper type checking.
        TResult: Type of value returned by app.run(). Use None if the app
                doesn't return anything.

    Example:
        ```python
        @dataclass
        class AppState:
            count: int = 0

        class MyApp(SlashedApp[AppState, None]):
            @SlashedApp.command_input("input-id")
            async def handle_input(self, value: str) -> None:
                state = self.context.get_data()
                state.count += 1
                await self.context.print(f"Count: {state.count}")
        ```
    """

    # Class-level storage for command input handlers: class name -> input id -> method name
    _command_handlers: ClassVar[dict[str, dict[str, str]]] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Collect the methods marked with `command_input`, inherited ones included."""
        super().__init_subclass__(**kwargs)
        handlers: dict[str, str] = {}
        for klass in reversed(cls.__mro__):
            for attr_name, attr in vars(klass).items():
                if (input_id := getattr(attr, _INPUT_ID_ATTR, None)) is not None:
                    handlers[input_id] = attr_name
        cls._command_handlers[cls.__name__] = handlers

    def __init__(
        self,
        store: CommandStore | None = None,
        data: TContext | None = None,
        commands: list[type[SlashedCommand] | BaseCommand] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        """Initialize app with command store.

        Args:
            data: Optional context data
            commands: Optional list of commands to register
            store: Optional command store (creates new one if not provided)
            *args: Arguments passed to textual.App
            **kwargs: Keyword arguments passed to textual.App
        """
        super().__init__(*args, **kwargs)
        self.store = store or CommandStore()
        self.store._initialize_sync()
        writer = TextualOutputWriter(self)
        self.context = self.store.create_context(data=data, output_writer=writer)
        if commands:
            for command in commands:
                self.store.register_command(command)

    def get_suggester(self) -> SlashedSuggester:
        """Get a suggester configured for this app's store and context."""
        return SlashedSuggester(store=self.store, context=self.context)

    def bind_output(self, output_id: str, widget_query: str, default: bool = False) -> None:
        """Bind an output stream to a widget.

        Args:
            output_id: ID for this output stream
            widget_query: CSS query to find the target widget
            default: Whether this is the default output
        """
        writer = self.context.output
        if not isinstance(writer, TextualOutputWriter):
            msg = "Output writer is not a TextualOutputWriter"
            raise TypeError(msg)
        writer.bind(output_id, widget_query, default=default)

    @classmethod
    def command_input(
        cls,
        input_id: str,
    ) -> Callable[[Callable[[Any, str], Awaitable[None]]], Callable[[Any, str], Awaitable[None]]]:
        """Register an Input widget to handle commands.

        Args:
            input_id: ID of the Input widget that should handle commands

        Example:
            ```python
            @command_input("my-input")
            async def handle_my_input(self, value: str) -> None:
                # Handle non-command text input here
                await self.context.print(f"Echo: {value}")
            ```
        """

        def decorator(
            method: Callable[[Any, str], Awaitable[None]],
        ) -> Callable[[Any, str], Awaitable[None]]:
            # Only mark the method: inside a class body `cls` is the base class the
            # decorator is reached through, the subclass collects it in __init_subclass__.
            setattr(method, _INPUT_ID_ATTR, input_id)
            return method

        return decorator

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        """Handle input submission."""
        input_widget = event.input
        handlers = self._command_handlers.get(self.__class__.__name__, {})
        if input_widget.id is None or (
            input_widget.id not in handlers and input_widget.id != "command-input"
        ):
            return

        value = event.value

        if value.startswith("/"):
            # In a worker: the app handles no other message until this method returns
            input_widget.value = ""
            self.run_worker(partial(self._execute_command, value[1:]), group="slashed-command")
            return

        # For non-command input, call handler only if registered
        if handler_name := handlers.get(input_widget.id):
            handler = getattr(self, handler_name)
            input_widget.value = ""
            self.run_worker(partial(self._handle_text, handler, value), group="slashed-command")

    async def _execute_command(self, command: str) -> None:
        """Execute a command of the command input."""
        try:
            await self.store.execute_command(command, self.context)
        except ExitCommandError:
            self.exit()
        except Exception as e:  # noqa: BLE001
            try:
                await self.context.print(f"Error: {e}")
            except Exception:  # noqa: BLE001
                self.log(f"Error: {e}")

    async def _handle_text(self, handler: Callable[[str], Awaitable[None]], text: str) -> None:
        """Pass other text of the command input to its handler."""
        await handler(text)
