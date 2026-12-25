"""Textual suggester adapter for Slashed."""

from typing import TYPE_CHECKING, Any

from prompt_toolkit.document import Document
from textual.suggester import Suggester

from slashed.completion import CompletionContext, insert_completion
from slashed.log import get_logger


if TYPE_CHECKING:
    from slashed.base import CommandContext
    from slashed.store import CommandStore

logger = get_logger(__name__)


class SlashedSuggester(Suggester):
    """Adapts a Slashed CompletionProvider to Textual's Suggester interface."""

    def __init__(
        self,
        store: CommandStore,
        context: CommandContext[Any],
        case_sensitive: bool = False,
    ) -> None:
        """Initialize suggester with store and context.

        Args:
            store: Command store for looking up commands and completers
            context: Command execution context
            case_sensitive: Whether to use case-sensitive matching
        """
        # Textual would pass the casefolded input, and cache results although they depend on
        # the store, the context and dynamic completers.
        super().__init__(use_cache=False, case_sensitive=True)
        self._store = store
        self.context = context
        self._ignore_case = not case_sensitive

    def _matches(self, text: str, word: str) -> bool:
        """Whether `text` starts with the typed `word`."""
        start = text[: len(word)]
        return start == word or (self._ignore_case and start.casefold() == word.casefold())

    async def get_suggestion(self, value: str) -> str | None:  # noqa: PLR0911
        """Get completion suggestion for current input value."""
        if not value.startswith("/"):
            return None

        if value == "/":
            return None

        # Create document for current input
        document = Document(text=value, cursor_position=len(value))
        completion_context = CompletionContext(document=document, command_context=self.context)

        try:
            # If we have a command, use its completer
            if " " in value:  # Has arguments
                cmd_name = value.split(maxsplit=1)[0][1:]  # Remove slash
                if command := self._store.get_command(cmd_name):  # noqa: SIM102
                    if completer := command.get_completer():
                        current_word = completion_context.current_word
                        # Find first matching completion
                        async for completion in completer.get_completions(completion_context):
                            if not self._matches(completion.text, current_word):
                                continue
                            # Replace the current word, keep the rest as typed. Only text
                            # after the cursor can be shown, no opening quote before it.
                            suggestion = insert_completion(value, completion)
                            if self._matches(suggestion, value):
                                return suggestion
                        return None

                return None

            # Otherwise complete command names
            word = value[1:]  # Remove slash
            for cmd in self._store.list_commands(ctx=self.context):
                if self._matches(cmd.name, word):
                    return f"/{cmd.name}"

        except Exception:  # noqa: BLE001
            return None

        return None
