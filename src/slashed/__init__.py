"""Slashed: main package.

Slash commands and autocompletions.
"""

from importlib.metadata import version

# PEP 810 (effective on 3.15+): the shell executor pulls in bashlex (~80 ms), and is only
# needed when ShellExecutor is used.
__lazy_modules__ = frozenset({"slashed.shell_executor"})

__version__ = version("slashed")
__title__ = "Slashed"

__author__ = "Philipp Temminghoff"
__author_email__ = "philipptemminghoff@googlemail.com"
__copyright__ = "Copyright (c) 2024 Philipp Temminghoff"
__license__ = "MIT"
__url__ = "https://github.com/phil65/slashed"

from slashed.annotations import Short
from slashed.base import (
    BaseCommand,
    Command,
    CommandContext,
    CommandResult,
    OutputWriter,
    ParsedCommand,
    ParsedCommandArgs,
    parse_command,
)
from slashed.commands import SlashedCommand
from slashed.completion import CompletionContext, CompletionItem, CompletionProvider
from slashed.completers import (
    CallbackCompleter,
    ChainedCompleter,
    ChoiceCompleter,
    EnvVarCompleter,
    KeywordCompleter,
    MultiValueCompleter,
    PathCompleter,
)
from slashed.router import CommandRouter, Route, RouteInfo, ParsedRoute
from slashed.exceptions import CommandError, ExitCommandError
from slashed.output import (
    DefaultOutputWriter,
    Markup,
    QueueOutputWriter,
    CallbackOutputWriter,
    TransformOutputWriter,
)
from slashed.shell_executor import ShellExecutor
from slashed.store import CommandStore
from slashed.registry import CommandRegistry
from slashed.events import (
    CommandExecutedEvent,
    CommandOutputEvent,
    CommandRegisteredEvent,
    CommandUnregisteredEvent,
)

__all__ = [  # noqa: RUF022
    # Core
    "Short",
    "BaseCommand",
    "Command",
    "CommandContext",
    "CommandResult",
    "CommandRouter",
    "ShellExecutor",
    "Route",
    "RouteInfo",
    "ParsedRoute",
    "CommandExecutedEvent",
    "CommandOutputEvent",
    "CommandRegisteredEvent",
    "CommandUnregisteredEvent",
    "CommandError",
    "CommandStore",
    "OutputWriter",
    "ParsedCommand",
    "ParsedCommandArgs",
    "SlashedCommand",
    "parse_command",
    "CommandRegistry",
    "CallbackOutputWriter",
    "QueueOutputWriter",
    "TransformOutputWriter",
    # Completion
    "CompletionContext",
    "CompletionItem",
    "CompletionProvider",
    # Completers
    "CallbackCompleter",
    "ChainedCompleter",
    "ChoiceCompleter",
    "EnvVarCompleter",
    "KeywordCompleter",
    "MultiValueCompleter",
    "PathCompleter",
    # Output
    "DefaultOutputWriter",
    "Markup",
    # Exceptions
    "ExitCommandError",
    # Version
    "__version__",
]
