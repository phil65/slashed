"""Command completion system."""

import re
from typing import TYPE_CHECKING, Any

from prompt_toolkit.completion import Completer, Completion

from slashed import CompletionContext
from slashed.completion import insert_completion, split_typed_line
from slashed.log import get_logger
from slashed.store import CommandStore
from slashed.utils import get_first_line


if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterable

    from prompt_toolkit.document import Document

    from slashed import CommandContext
    from slashed.base import OutputWriter


logger = get_logger(__name__)


class PromptToolkitCompleter[TContextData = Any](Completer):
    """Adapts our completion system to prompt-toolkit."""

    def __init__(
        self,
        store: CommandStore | None = None,
        data: TContextData | None = None,
        output_writer: OutputWriter | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Initialize completer.

        Args:
            store: Command store. Creates an empty one if not provided.
            data: Context data
            output_writer: Optional custom output writer
            metadata: Additional metadata
        """
        self._store = store or CommandStore()
        # Cast to CommandContext[T] since we know the type is preserved
        self._context: CommandContext[TContextData] = self._store.create_context(
            data, output_writer, metadata
        )

    def get_completions(self, document: Document, complete_event: Any) -> Iterable[Completion]:
        """Sync completions - not used but required by interface."""
        return []

    async def get_completions_async(
        self, document: Document, complete_event: Any
    ) -> AsyncGenerator[Completion]:
        """Get completions for the current context."""
        text = document.text_before_cursor.lstrip()

        if not text.startswith("/"):
            return

        completion_context = CompletionContext[TContextData](
            document, command_context=self._context
        )

        try:
            # If the cursor is behind the command name, use the command's completer
            word = text[1:]  # Remove slash
            if any(char.isspace() for char in word):
                cmd_name = text.split()[0][1:]
                if (command := self._store.get_command(cmd_name)) and (
                    completer := command.get_completer()
                ):
                    line = document.text_before_cursor
                    start = split_typed_line(line)[-1].start
                    async for item in completer.get_completions(completion_context):
                        yield Completion(
                            insert_completion(line, item)[start:],
                            start_position=start - len(line),
                            display=item.text,
                            display_meta=get_first_line(item.metadata),
                        )
                return

            # Otherwise complete command names. The rest of the name, behind the cursor,
            # stays in the line
            rest = re.split(r"\s", document.text_after_cursor, maxsplit=1)[0]
            for cmd in self._store.list_commands(ctx=self._context):
                if cmd.name.startswith(word):
                    has_rest = rest and cmd.name[len(word) :].endswith(rest)
                    yield Completion(
                        cmd.name.removesuffix(rest) if has_rest else cmd.name,
                        start_position=-len(word),
                        display=cmd.name,
                        display_meta=get_first_line(cmd.description),
                    )

        except RuntimeError as e:
            if "No command context available" in str(e):
                logger.debug(
                    "Command completion failed: command context not provided to "
                    "PromptToolkitCompleter. This is required for argument completion "
                    "but command name completion will still work. Text: '%s'",
                    text,
                )
            else:
                msg = "Unexpected RuntimeError during completion for text '%s': %s"
                logger.debug(msg, text, str(e), exc_info=True)
        except Exception as e:
            msg = "Completion failed for text '%s': %s (%s)"
            logger.debug(msg, text, str(e), type(e).__name__, exc_info=True)
