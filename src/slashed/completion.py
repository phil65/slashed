"""Command completion system."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any, TypeVar

from slashed.log import get_logger


if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from prompt_toolkit.document import Document

    from slashed.base import BaseCommand, CommandContext
    from slashed.slashed_types import CompletionKind

TCommandData = TypeVar("TCommandData", default=Any)

logger = get_logger(__name__)

_OPTION_START = re.compile(r"--[^\s=]+=")


@dataclass(frozen=True, slots=True)
class TypedWord:
    """A word of a line which is being typed."""

    start: int
    """Where the value starts in the line: after `--name=`, at an opening quote"""

    value: str
    """The value, without quotes"""

    text: str
    """The whole word, without quotes"""


def is_apostrophe(line: str, pos: int, quote: str) -> bool:
    """Whether the character at ``pos`` is an apostrophe, which doesn't group words.

    A single quote after a letter or digit is one (`don't`, `the users' files`), and it
    doesn't end a quoted text either if there is also one after it (`'don't'`).

    Args:
        line: The whole line
        pos: Index of the character
        quote: The quote which is open there, or an empty string
    """
    return (
        line[pos] == "'"
        and quote != '"'
        and pos > 0
        and line[pos - 1].isalnum()
        and (not quote or line[pos + 1 : pos + 2].isalnum())
    )


def split_typed_line(line: str) -> list[TypedWord]:
    """Split a line which may end inside a word or a quoted string.

    Quotes and backslashes group words as in `split_words`, but nothing is an error. After
    whitespace, the last word is an empty one.
    """
    words: list[TypedWord] = []
    pos = 0
    while True:
        while pos < len(line) and line[pos].isspace():
            pos += 1
        option = match.group() if (match := _OPTION_START.match(line, pos)) else ""
        pos += len(option)
        start = pos
        value, quote = "", ""
        while pos < len(line) and (quote or not line[pos].isspace()):
            char, following = line[pos], line[pos + 1 : pos + 2]
            if is_apostrophe(line, pos, quote):
                value += char
            elif char == quote:
                quote = ""
            elif not quote and (
                # A single one inside a word doesn't group words, as in `split_words`
                char == '"' or (char == "'" and (pos == start or "'" in line[pos + 1 :]))
            ):
                quote = char
            elif char == "\\" and quote != "'" and _is_escaped(following, quote):
                value += following
                pos += 1
            else:
                value += char
            pos += 1
        words.append(TypedWord(start, value, option + value))
        if pos >= len(line):
            return words


def _is_escaped(char: str, quote: str) -> bool:
    r"""Whether a backslash before a character is an escape.

    Outside of quotes it always is for the command, but `C:\Us` is meant as a path.
    """
    return char != "" and (char in '"\\' or (not quote and (char == "'" or char.isspace())))


@dataclass
class CompletionItem:
    """Single completion suggestion."""

    text: str
    """Text to insert"""

    display: str | None = None
    """Optional display text (defaults to text)"""

    metadata: str | None = None
    """Additional information to show"""

    kind: CompletionKind | None = None
    """Type of completion item"""

    sort_text: str | None = None
    """Optional text to use for sorting (defaults to text)"""

    quote: bool = True
    """Whether to insert the text as one argument, in quotes if it needs them. If False, it
    is inserted as it is, for example for several arguments at once."""


def insert_completion(line: str, item: CompletionItem) -> str:
    """Replace the value which is being typed at the end of a line with a completion."""
    start = split_typed_line(line)[-1].start
    text, quote = item.text, line[start : start + 1]
    if item.quote:
        if quote == "'" and "'" not in text:
            text = f"'{text}'"
        elif quote in ("'", '"') or not text or re.search(r"""[\s"'\\]""", text):
            # Not single quotes: with an apostrophe before them, they don't group words
            text = '"' + re.sub(r'(["\\])', r"\\\1", text) + '"'
    return line[:start] + text


class CompletionContext[TCommandData]:
    """Context for completion operations.

    Type Parameters:
        TCommandData: Type of the data in the associated CommandContext. Used when
                     completions need to access the command context data.
    """

    def __init__(
        self,
        document: Document,
        command_context: CommandContext[TCommandData] | None = None,
    ) -> None:
        """Initialize completion context.

        Args:
            document: Current document being completed
            command_context: Optional command execution context
        """
        self._document = document
        self._command_context = command_context
        self._command_name: str | None = None
        self._args: list[str] = []
        self._current_word: str = ""
        self._arg_position: int = 0
        self._parse_document()

    @property
    def command_context(self) -> CommandContext[TCommandData]:
        """Get command execution context.

        Returns:
            Command context

        Raises:
            RuntimeError: If command context is not set
        """
        if self._command_context is None:
            msg = "No command context available"
            raise RuntimeError(msg)
        return self._command_context

    def has_command_context(self) -> bool:
        """Check if command context is available."""
        return self._command_context is not None

    def _parse_document(self) -> None:
        """Parse document into command and arguments."""
        text = self._document.text.lstrip()
        before = self._document.text[: self._document.cursor_position].lstrip()
        words = split_typed_line(before)
        word = words[-1].value

        if not text.startswith("/"):
            self._command_name = None
            self._args = []
            self._current_word = word
            self._arg_position = 0
            return

        parts = [part.text for part in split_typed_line(text[1:])]
        if not parts[-1]:  # Nothing after the last space
            parts.pop()
        self._command_name = parts[0] if parts else None
        self._args = parts[1:]
        self._current_word = word
        # Index (in `command_args`) of the argument under the cursor: a word being
        # typed counts, after whitespace the next argument starts.
        self._arg_position = max(len(words) - 2, 0)
        logger.debug(
            "Parsed command %s with args %s. Current word: %s (position %d)",
            self._command_name,
            self._args,
            self._current_word,
            self._arg_position,
        )

    @property
    def command_name(self) -> str | None:
        """Get current command name if any."""
        return self._command_name

    @property
    def current_word(self) -> str:
        """Get word being completed.

        Everything after the last whitespace outside of quotes, without `--name=` and quotes.
        """
        return self._current_word

    @property
    def arg_position(self) -> int:
        """Get current argument position."""
        return self._arg_position

    @property
    def command_args(self) -> list[str]:
        """Get current command arguments."""
        return self._args


class CompletionProvider(ABC):
    """Base class for completion providers."""

    @abstractmethod
    def get_completions(
        self,
        context: CompletionContext[Any],
    ) -> AsyncIterator[CompletionItem]:
        """Get completion suggestions."""


class CommandCompleter:
    """Main command completion implementation."""

    def __init__(self, commands: dict[str, BaseCommand]) -> None:
        """Initialize command completer.

        Args:
            commands: Mapping of command names to command instances
        """
        self._commands = commands
        self._global_providers: list[CompletionProvider] = []

    def add_global_provider(self, provider: CompletionProvider) -> None:
        """Add a global completion provider."""
        self._global_providers.append(provider)

    async def get_completions(
        self,
        context: CompletionContext[Any],
    ) -> AsyncIterator[CompletionItem]:
        """Get completions for the current context."""
        # If at start of command, complete command names
        logger.debug("Getting completions for command %s", context.command_name)
        if not context.command_name:
            word = context.current_word.lstrip("/")  # Remove slash for matching
            cmd_ctx = context.command_context if context.has_command_context() else None
            matching_commands = [
                name
                for name, cmd in self._commands.items()
                if name.startswith(word) and (cmd_ctx is None or cmd.is_visible(cmd_ctx))
            ]

            # If exactly one match, complete it
            if len(matching_commands) == 1:
                meta = self._commands[matching_commands[0]].description
                cmd = matching_commands[0]
                yield CompletionItem(text=cmd, metadata=meta, kind="command")
            # If multiple matches, show all
            elif len(matching_commands) > 1:
                for name in matching_commands:
                    meta = self._commands[name].description
                    yield CompletionItem(text=name, metadata=meta, kind="command")
            return
        # Get command-specific completions
        # Get command-specific completions
        command = self._commands.get(context.command_name)
        if command and (completer := command.get_completer()):
            logger.debug("Fetching completions for command %s", command.name)
            async for item in completer.get_completions(context):
                yield item

        # Get global completions
        for provider in self._global_providers:
            logger.debug("Fetching completions for provider %r", provider)
            async for item in provider.get_completions(context):
                yield item
