"""Multi-line command input widget with completion support."""

import re
from typing import TYPE_CHECKING, ClassVar, Literal

from prompt_toolkit.document import Document
from textual.binding import Binding
from textual.events import Key  # noqa: TC002
from textual.widgets import TextArea

from slashed.base import split_words
from slashed.completion import CompletionContext, CompletionItem
from slashed.exceptions import CommandError
from slashed.textual_adapter.command_base import CommandWidgetMixin, split_current_word
from slashed.textual_adapter.dropdown import CompletionOption


if TYPE_CHECKING:
    from collections.abc import Sequence

    from textual.reactive import Reactive


def _is_valid(command: str) -> bool:
    """Whether a command line can be split into words."""
    try:
        split_words(command)
    except CommandError:
        return False
    return True


def _count_command_lines(lines: Sequence[str]) -> int:
    """How many lines the command takes that ``lines`` start with.

    One, or those up to the end of a double quote that is open at its end. Single quotes
    don't count: `split_words` accepts them unmatched, as apostrophes.
    """
    if _is_valid(lines[0]):
        return 1
    quoted = False
    for count, line in enumerate(lines, 1):
        quoted ^= re.sub(r"\\.", "", line).count('"') % 2 == 1
        if not quoted:
            return count
    return len(lines)


class CommandTextArea[TContext](TextArea, CommandWidgetMixin[TContext]):  # type: ignore[override]
    """Multi-line command input with completion support.

    Enter runs a command in the first line (a double-quoted argument can span several
    lines). The lines after it stay in the field.

    Type Parameters:
        TContext: Type of the context data available to commands via ctx.get_data()
    """

    DEFAULT_CSS = """
    CommandTextArea {
        height: 5;
        border: solid $primary;
    }
    """

    value: Reactive[str]

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("up", "navigate_up", "Previous suggestion", show=False),
        Binding("down", "navigate_down", "Next suggestion", show=False),
        Binding("escape", "hide_dropdown", "Hide suggestions", show=False),
        Binding("tab", "accept_completion", "Accept completion", show=False),
    ]

    def __init__(
        self,
        *,
        context_data: TContext | None = None,
        output_id: str = "main-output",
        status_id: str | None = None,
        show_notifications: bool = False,
        enable_system_commands: bool = False,
        # TextArea specific parameters
        language: str | None = None,
        theme: str = "css",
        soft_wrap: bool = True,
        tab_behavior: Literal["focus", "indent"] = "focus",
        # Widget parameters
        id: str | None = None,  # noqa: A002
        classes: str | None = None,
        disabled: bool = False,
    ) -> None:
        # Initialize TextArea with its parameters
        TextArea.__init__(
            self,
            language=language,
            theme=theme,
            soft_wrap=soft_wrap,
            tab_behavior=tab_behavior,
            id=id,
            classes=classes,
            disabled=disabled,
        )
        # Initialize base with shared parameters
        CommandWidgetMixin.__init__(
            self,
            context_data=context_data,
            output_id=output_id,
            status_id=status_id,
            show_notifications=show_notifications,
            enable_system_commands=enable_system_commands,
        )

    # Protocol implementation
    def get_first_line(self) -> str:
        """Get content of first line."""
        lines = self.text.splitlines()
        return lines[0] if lines else ""

    def clear_input(self) -> None:
        """Clear all input."""
        self.clear()

    def _run_command(self, *, complete_name: bool = False) -> None:
        """Run the command the text starts with, and remove it from the text.

        A command that can't be split into words stays: running it only prints the error.
        """
        lines = self.document.lines
        count = _count_command_lines(lines)
        command = "\n".join(lines[:count])[1:]  # Without the slash
        if complete_name:
            command = self._complete_command_name(command)
        self._create_command_task(command)
        if _is_valid(command):
            end = (count, 0) if count < len(lines) else self.document.end
            self.delete((0, 0), end)

    def get_cursor_screen_position(self) -> tuple[int, int]:
        """Get cursor position in screen coordinates."""
        return self.cursor_screen_offset

    async def _get_completions(self) -> list[CompletionItem]:
        first_line = self.get_first_line()
        if not first_line.startswith("/"):
            return []

        document = Document(text=first_line, cursor_position=len(first_line))
        completion_context = CompletionContext(document=document, command_context=self.context)

        parts = first_line[1:].split()
        self.logger.debug("Getting completions for parts: %s", parts)

        # Command name completion
        if not parts or (len(parts) == 1 and not first_line.endswith(" ")):
            text = completion_context.current_word.lstrip("/")
            self.logger.debug("Command completion for: %r", text)
            matches = [cmd for cmd in self.store.list_commands() if cmd.name.startswith(text)]
            return [
                CompletionItem(text=cmd.name, metadata=cmd.description, kind="command")
                for cmd in matches
            ]

        # Argument completion
        command_name = parts[0]
        if command := self.store.get_command(command_name):
            if command_name == "help":
                # Special case for help command - filter by current argument
                _, current_arg = split_current_word(first_line)
                self.logger.debug("Help completion filtering with arg: %r", current_arg)
                matches = [
                    cmd for cmd in self.store.list_commands() if cmd.name.startswith(current_arg)
                ]
                return [
                    CompletionItem(
                        text=cmd.name,
                        metadata=cmd.description,
                        kind="command-arg",
                    )
                    for cmd in matches
                ]

            # For other commands, use their completer
            if completer := command.get_completer():
                self.logger.debug("Found completer for command: %s", command_name)

                # Create a new document for just the argument part
                _, arg_text = split_current_word(first_line)
                arg_document = Document(text=arg_text, cursor_position=len(arg_text))
                arg_context = CompletionContext(document=arg_document, command_context=self.context)

                self.logger.debug("Getting completions for argument: %r", arg_text)
                completions = [i async for i in completer.get_completions(arg_context)]
                self.logger.debug("Got %d completions", len(completions))
                return completions

        return []

    async def _update_completions(self) -> None:
        """Update the completion dropdown."""
        self.logger.debug("Updating completions...")

        completions = await self._get_completions()
        self._dropdown.clear_options()

        if completions:
            # Add completion options to dropdown
            options = [CompletionOption(completion) for completion in completions]
            self._dropdown.add_options(options)

            self.logger.debug("Added %s options to dropdown", len(options))

            # Show dropdown
            self._showing_dropdown = True
            self._dropdown.display = True

            # Position dropdown below current line
            x, y = self.get_cursor_screen_position()
            self._dropdown.styles.offset = (x, y + 1)

            # Update selection
            if self._dropdown.option_count:
                self._dropdown.highlighted = 0
            self._selection_moved = False
        else:
            self.logger.debug("No completions found, hiding dropdown")
            self.action_hide_dropdown()

    def action_hide_dropdown(self) -> None:
        """Hide the completion dropdown."""
        if self._showing_dropdown:
            self._dropdown.display = False
            self._showing_dropdown = False

    def action_navigate_up(self) -> None:
        """Move selection up in dropdown."""
        if self._showing_dropdown and self._dropdown.option_count:
            self._dropdown.action_cursor_up()
            self._selection_moved = True

    def action_navigate_down(self) -> None:
        """Move selection down in dropdown."""
        if self._showing_dropdown and self._dropdown.option_count:
            self._dropdown.action_cursor_down()
            self._selection_moved = True

    def action_accept_completion(self) -> None:
        """Accept the currently selected completion."""
        if not self._showing_dropdown or self._dropdown.highlighted is None:
            return

        option = self._dropdown.get_option_at_index(self._dropdown.highlighted)
        if not isinstance(option, CompletionOption):
            return

        completion = option.completion
        first_line = self.get_first_line()
        parts = first_line[1:].split()

        if not parts or (len(parts) == 1 and not first_line.endswith(" ")):
            # Command completion - replace first line
            new_line = f"/{completion.text}"
        else:
            # Argument completion - replace the word being typed, keep the rest
            start, _ = split_current_word(first_line)
            new_line = f"{start}{completion.text}"

        # Replace first line while keeping rest of content
        lines = self.text.splitlines()
        if lines:
            lines[0] = new_line
        else:
            lines = [new_line]
        self.load_text("\n".join(lines))

        # Move cursor to end of completed text
        self.move_cursor((0, len(new_line)))

        self.action_hide_dropdown()

    def on_key(self, event: Key) -> None:
        """Handle special keys."""
        # First handle dropdown-specific keys
        if self._showing_dropdown:
            match event.key:
                case "up":
                    self.action_navigate_up()
                    event.prevent_default()
                    event.stop()
                case "down":
                    self.action_navigate_down()
                    event.prevent_default()
                    event.stop()
                case "escape":
                    self.action_hide_dropdown()
                    event.prevent_default()
                    event.stop()
                case "tab":
                    self.action_accept_completion()
                    event.prevent_default()
                    event.stop()
                case "enter" if self._selection_moved:
                    self.action_accept_completion()
                    event.prevent_default()
                    event.stop()
                    return
                case "enter":
                    # The first option is highlighted without the user choosing it
                    self._run_command(complete_name=True)
                    event.prevent_default()
                    event.stop()
                    return

        # Handle enter for command/text submission
        if event.key == "enter" and self.is_command_mode:
            self._run_command()
            event.prevent_default()
            event.stop()

    async def on_text_area_changed(self, message: TextArea.Changed) -> None:
        """Handle text changes."""
        if self.is_command_mode:
            await self._update_completions()
        else:
            self.action_hide_dropdown()
