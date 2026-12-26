"""Base class for command input widgets."""

import asyncio
import logging
from typing import TYPE_CHECKING, Any, cast

from textual.message import Message

from slashed import CommandStore
from slashed.exceptions import CommandError, ExitCommandError
from slashed.textual_adapter.app import TextualOutputWriter
from slashed.textual_adapter.dropdown import CommandDropdown, CompletionOption
from slashed.textual_adapter.log import UINotificationHandler


if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import App
    from textual.screen import Screen
    from textual.widget import Widget
    from textual.worker import Worker
    from textual.worker_manager import WorkerManager

    from slashed.completion import CompletionItem

_COMPLETION_GROUP = "slashed-completion"


def split_current_word(line: str) -> tuple[str, str]:
    """Split a line into the part to keep and the word being typed (empty after a space)."""
    words = line.split()
    word = words[-1] if words and not line[-1].isspace() else ""
    return line[: len(line) - len(word)], word


class CommandWidgetMixin[TContext]:
    """Mixin that adds command functionality to input widgets."""

    id: str | None
    screen: Screen[Any]
    post_message: Callable[..., Any]
    app: App[Any]
    run_worker: Callable[..., Worker[Any]]
    workers: WorkerManager

    def __init__(
        self,
        *,  # Force keyword arguments
        context_data: TContext | None = None,
        output_id: str = "main-output",
        status_id: str | None = None,
        show_notifications: bool = False,
        enable_system_commands: bool = False,
    ) -> None:
        # Create store internally
        self.store = CommandStore(enable_system_commands=enable_system_commands)
        self.store._initialize_sync()
        self.output_writer = TextualOutputWriter(self.app, cast("Widget", self))
        self.context = self.store.create_context(
            data=context_data, output_writer=self.output_writer
        )
        self._showing_dropdown = False
        self._completed_line = ""  # which the options in the dropdown are for
        self._accepted_line: str | None = None  # suppresses reopening dropdown after Tab/Enter
        self._selection_moved = False  # by the user, since the dropdown was filled
        self._command_tasks: set[asyncio.Task[None]] = set()
        self.logger = logging.getLogger(f"slashed.textual.command_input.{self.id}")
        self._output_id = output_id
        self._status_id = status_id
        if show_notifications:
            handler = UINotificationHandler(self)  # type: ignore
            handler.setLevel(logging.DEBUG)
            self.logger.addHandler(handler)

    def get_first_line(self) -> str:
        """Get content of first line."""
        raise NotImplementedError

    def clear_input(self) -> None:
        """Clear all input content."""
        raise NotImplementedError

    def get_cursor_screen_position(self) -> tuple[int, int]:
        """Get cursor position in screen coordinates."""
        raise NotImplementedError

    @property
    def is_command_mode(self) -> bool:
        """Check if current input is a command."""
        return self.get_first_line().startswith("/")

    def _complete_command_name(self, command: str) -> str:
        """The command name a single word stands for if only one name starts with it."""
        if not command or self.store.get_command(command):
            return command
        names = [
            cmd.name
            for cmd in self.store.list_commands(ctx=self.context)
            if cmd.name.startswith(command)
        ]
        return names[0] if len(names) == 1 else command

    def on_mount(self) -> None:
        """Set up when mounted."""
        self.store._initialize_sync()
        # No id: a new widget with the same id may come before this dropdown is gone
        self._dropdown = CommandDropdown()
        self._dropdown.can_focus = False
        self._dropdown.display = False
        self.screen.mount(self._dropdown)
        if self._output_id:
            self.output_writer.bind("main", f"#{self._output_id}", default=True)
        if self._status_id:
            self.output_writer.bind("status", f"#{self._status_id}")

    def on_unmount(self) -> None:
        """Cancel all running tasks and remove the dropdown when unmounting."""
        if self._dropdown.is_attached:
            self._dropdown.remove()
        for task in self._command_tasks:
            task.cancel()

    async def _get_completions(self) -> list[CompletionItem]:
        """Get the completions for the first line."""
        raise NotImplementedError

    def _request_completions(self) -> None:
        """Fetch the completions for the first line and show them.

        In a worker: a slow completer doesn't hold up the keys which are typed meanwhile.
        """
        self.run_worker(self._update_completions, group=_COMPLETION_GROUP, exclusive=True)

    async def _update_completions(self) -> None:
        """Update the completion dropdown."""
        self.logger.debug("Updating completions...")

        line = self.get_first_line()
        try:
            completions = await self._get_completions()
        except Exception:
            self.logger.exception("Completing %r failed", line)
            completions = []
        self._completed_line = line
        self._dropdown.clear_options()
        if not completions:
            self.logger.debug("No completions found, hiding dropdown")
            self._hide_dropdown()
            return

        self._dropdown.add_options([CompletionOption(completion) for completion in completions])
        self.logger.debug("Added %s options to dropdown", len(completions))
        self._showing_dropdown = True
        self._dropdown.display = True
        self._place_dropdown()
        self._dropdown.highlighted = 0
        self._selection_moved = False

    def _place_dropdown(self) -> None:
        """Put the dropdown below the line of the cursor, or above it if there is more room."""
        x, y = self.get_cursor_screen_position()
        dropdown, screen = self._dropdown, self.screen.size
        width = dropdown.size.width or screen.width - dropdown.gutter.width
        height = dropdown.get_content_height(screen, screen, width) + dropdown.gutter.height
        limit = dropdown.styles.base.max_height  # From the CSS
        if limit is not None:
            height = min(height, int(limit.resolve(screen, screen)))
        below = screen.height - y - 1
        if height <= below or y <= below:
            dropdown.styles.max_height = min(height, below)
            dropdown.styles.offset = (x, y + 1)
        else:
            height = min(height, y)
            dropdown.styles.max_height = height
            dropdown.styles.offset = (x, y - height)

    def _hide_dropdown(self) -> None:
        if self._showing_dropdown:
            self._dropdown.display = False
            self._showing_dropdown = False

    def action_hide_dropdown(self) -> None:
        """Hide the completion dropdown, also the one which is about to open."""
        self.workers.cancel_group(self, _COMPLETION_GROUP)  # ty: ignore[invalid-argument-type]
        self._hide_dropdown()

    def _get_highlighted(self) -> CompletionItem | None:
        """The highlighted completion, unless it is for a line which has changed since."""
        if (
            not self._showing_dropdown
            or self._dropdown.highlighted is None
            or self._completed_line != self.get_first_line()
        ):
            return None
        option = self._dropdown.get_option_at_index(self._dropdown.highlighted)
        return option.completion if isinstance(option, CompletionOption) else None

    async def _execute_command(self, command: str) -> None:
        """Execute a command and emit result."""
        try:
            await self.store.execute_command(command, self.context)
            self.post_message(self.CommandExecuted(command))
        except ExitCommandError as e:
            # Exit command requested - post app exit message
            self.app.exit(str(e))
        except CommandError as e:
            # Regular command error - just show message
            await self._print_error(f"Error: {e}")
        except Exception as e:  # noqa: BLE001
            # Unexpected error
            await self._print_error(f"Unexpected error: {e}")

    async def _print_error(self, message: str) -> None:
        """Print an error, or show it as a notification if there is no place for output."""
        try:
            await self.context.print(message)
        except Exception:
            self.logger.exception("Printing %r failed", message)
            self.app.notify(message, severity="error", markup=False)

    def _create_command_task(self, command: str) -> None:
        """Create and store a command execution task."""
        task = asyncio.create_task(self._execute_command(command))

        def _done_callback(t: asyncio.Task[None]) -> None:
            self._command_tasks.discard(t)

        task.add_done_callback(_done_callback)
        self._command_tasks.add(task)

    class CommandExecuted(Message):
        """Posted when a command is executed."""

        def __init__(self, command: str) -> None:
            self.command = command
            super().__init__()

    class InputSubmitted(Message):
        """Regular text input was submitted."""

        def __init__(self, text: str) -> None:
            self.text = text
            super().__init__()
