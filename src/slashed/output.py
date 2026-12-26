"""Output implementations for command system."""

import inspect
import sys
from typing import TYPE_CHECKING, Any

from slashed.base import OutputWriter


if TYPE_CHECKING:
    import asyncio
    from collections.abc import Awaitable, Callable

    from rich.console import Console


class Markup(str):
    """Message whose markup is interpreted, for commands which style their output.

    Output writers show plain strings as they are. Rich based writers read this as rich
    markup, the Textual one as Textual markup, others print the tags. Escape foreign text
    in it (`rich.markup.escape` / `textual.markup.escape`).

    Example:
        ```python
        await ctx.print(Markup(f"[bold]{escape(title)}[/]"))
        ```
    """

    __slots__ = ()


class DefaultOutputWriter(OutputWriter):
    """Default output implementation using rich if available.

    Messages are printed as plain text, `Markup` messages as rich markup.
    In a pipe or a file, the lines of a message stay as they are. In a terminal (or with a
    `width`) they are wrapped between words, unless one is longer than a line (a URL).
    """

    def __init__(self, **console_kwargs: Any) -> None:
        """Initialize output writer.

        Args:
            **console_kwargs: Optional kwargs passed to rich.Console constructor.
                `markup=True` interprets markup in every message.
        """
        console_kwargs.setdefault("markup", False)
        # Emoji codes (`:bug:`) belong to the markup
        console_kwargs.setdefault("emoji", console_kwargs["markup"])
        self._has_width = "width" in console_kwargs
        try:
            from rich.console import Console

            self._console: Console | None = Console(**console_kwargs)
        except ImportError:
            self._console = None

    async def print(self, message: str) -> None:
        """Write message to output.

        Uses rich.Console if available, else regular print().
        """
        if self._console is not None:
            self._print(self._console, message)
        else:
            print(message, file=sys.stdout)

    def _print(self, console: Console, message: str) -> None:
        from rich.cells import cell_len
        from rich.segment import Segment, Segments

        if not isinstance(message, str):  # A rich renderable, which needs the width
            console.print(message)
            return
        isatty = getattr(console.file, "isatty", None)
        wraps = self._has_width or (isatty is not None and isatty())
        markup = True if isinstance(message, Markup) else None  # None: as the console does
        if wraps or console.is_terminal:  # `FORCE_COLOR` makes a pipe a terminal
            fits = all(cell_len(word) <= console.width for word in message.split())
            console.print(message, markup=markup, emoji=markup, soft_wrap=not (wraps and fits))
        else:
            # As a segment: printing a text replaces tabs
            text = console.render_str(message, markup=markup, emoji=markup).plain
            console.print(Segments([Segment(f"{text}\n")]), soft_wrap=True, end="")


class QueueOutputWriter(DefaultOutputWriter):
    """Output writer that puts messages in queue."""

    def __init__(self, queue: asyncio.Queue[str]) -> None:
        self.queue = queue

    async def print(self, message: str) -> None:
        await self.queue.put(message)


class CallbackOutputWriter(OutputWriter):
    """Output writer that directly delegates printing to a callback function.

    The callback can be either sync or async and is fully responsible for how
    the message is displayed/written.

    Examples:
        ```python
        # Async callback
        async def log_to_file(msg: str, file: str) -> None:
            with open(file, "a") as f:
                f.write(msg)

        # Sync callback
        def print_to_console(msg: str, prefix: str) -> None:
            print(f"{prefix}: {msg}")

        writer1 = CallbackOutputWriter(log_to_file, "output.log")
        writer2 = CallbackOutputWriter(print_to_console, prefix="Debug")
        ```
    """

    def __init__(
        self,
        callback: Callable[..., Any | Awaitable[Any]],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        """Initialize with callback and its arguments."""
        self._callback = callback
        self._args = args
        self._kwargs = kwargs

    async def print(self, message: str) -> None:
        """Write message using callback."""
        result = self._callback(message, *self._args, **self._kwargs)
        if inspect.isawaitable(result):
            await result


class TransformOutputWriter(OutputWriter):
    """Output writer that transforms messages before printing via another writer.

    Unlike CallbackOutputWriter, this doesn't handle the actual output.
    Instead, it transforms the message and delegates printing to a base writer.
    Use this for adding prefixes, timestamps, or other message modifications.

    Example:
        ```python
        async def add_timestamp(msg: str, fmt: str = "%H:%M:%S") -> str:
            from datetime import datetime
            return f"[{datetime.now().strftime(fmt)}] {msg}"

        writer = TransformOutputWriter(add_timestamp, base_writer=console_writer)
        ```
    """

    def __init__(
        self,
        transform: Callable[..., Awaitable[str]],
        *args: Any,
        base_writer: OutputWriter | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize with transform function and base writer."""
        self._transform = transform
        self._args = args
        self._kwargs = kwargs
        self._base_writer = base_writer or DefaultOutputWriter()

    async def print(self, message: str) -> None:
        """Transform and write message."""
        transformed = await self._transform(message, *self._args, **self._kwargs)
        await self._base_writer.print(transformed)
