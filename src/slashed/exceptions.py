"""Command-related exceptions."""

from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from slashed.base import CommandResult


class CommandError(Exception):
    """Base exception for command-related errors."""


class ExitCommandError(CommandError):
    """Special exception to signal clean Session exit."""

    result: CommandResult | None = None
    """From `execute_shell`: the output of the commands which ran before the exit"""
