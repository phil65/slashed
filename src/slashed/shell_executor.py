"""Shell executor for bash-like command lines with pipes and chaining.

This module provides execution of command lines with shell semantics:
- Pipes: cmd1 | cmd2 | cmd3
- AND chaining: cmd1 && cmd2
- OR chaining: cmd1 || cmd2
- Sequential: cmd1 ; cmd2

Uses bashlex for parsing the command line into an AST.
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Any

import bashlex  # type: ignore[import-untyped]
import bashlex.ast  # type: ignore[import-untyped]
import bashlex.errors  # type: ignore[import-untyped]

from slashed.base import CommandResult, bool_flags, split_args
from slashed.exceptions import CommandError, ExitCommandError


if TYPE_CHECKING:
    from slashed.base import CommandContext
    from slashed.store import CommandStore


class ShellExecutor:
    """Executes bash-like command lines with pipes and chaining.

    This executor handles shell syntax like pipes (|), AND (&&), OR (||),
    and sequential (;) operators. It delegates individual command execution
    to the CommandStore.

    Example:
        ```python
        executor = ShellExecutor(store)
        result = await executor.execute("cat file.txt | grep error", ctx)
        ```
    """

    def __init__(self, store: CommandStore) -> None:
        """Initialize the shell executor.

        Args:
            store: Command store for resolving and executing commands
        """
        self.store = store

    async def execute(
        self,
        command_line: str,
        ctx: CommandContext[Any],
    ) -> CommandResult:
        """Execute a full command line (may have pipes, &&, ||, etc.).

        Args:
            command_line: The command line to execute
            ctx: Command context

        Returns:
            Result of the command line execution

        Raises:
            ExitCommandError: If a command asks to exit. Nothing after it runs; `result`
                has the output of the commands before it
        """
        # bashlex fails for input without a command
        lines = (line.strip() for line in command_line.split("\n"))
        if all(not line or line.startswith("#") for line in lines):
            return CommandResult()

        try:
            parts = bashlex.parse(command_line)
        except bashlex.errors.ParsingError as e:
            return CommandResult(stderr=f"Parse error: {e}", exit_code=1)
        except NotImplementedError as e:  # e.g. `$((1 + 2))`, `case`
            return CommandResult(stderr=f"Syntax not supported: {e}", exit_code=1)
        except AttributeError, TypeError:  # errors in bashlex, e.g. for `\\` alone
            return CommandResult(stderr="Parse error: invalid syntax", exit_code=1)

        # Before anything runs: `(check) && deploy` must not become `deploy`
        for part in parts:
            if error := _unsupported(part):
                return CommandResult(stderr=error, exit_code=1)

        # One part per line; output adds up, the exit code is the last one's
        results: list[CommandResult] = []
        for part in parts:
            try:
                results.append(await self._execute_node(part, ctx))
            except ExitCommandError as e:
                e.result = _joined([*results, e.result or CommandResult()])
                raise
        return _joined(results)

    async def _execute_node(
        self,
        node: bashlex.ast.node,
        ctx: CommandContext[Any],
    ) -> CommandResult:
        """Execute an AST node.

        Args:
            node: The AST node to execute
            ctx: Command context

        Returns:
            Result of execution
        """
        match node.kind:  # ty: ignore[missing-attribute]
            case "command":
                return await self._execute_command(node, ctx)
            case "pipeline":
                return await self._execute_pipeline(node, ctx)
            case "list":
                return await self._execute_list(node, ctx)
            case _:
                return CommandResult(stderr=_unsupported(node) or "", exit_code=1)

    async def _execute_command(
        self,
        node: bashlex.ast.node,
        ctx: CommandContext[Any],
    ) -> CommandResult:
        """Execute a simple command node.

        Redirections are not applied: each one adds a warning to stderr.

        Args:
            node: Command AST node
            ctx: Command context

        Returns:
            Result of command execution
        """
        # Extract words from the command (skip assignments for now)
        words: list[str] = []
        warnings = ""
        for part in node.parts:  # ty: ignore[missing-attribute]
            if part.kind == "word":
                words.append(part.word)
            elif part.kind == "redirect":
                warnings += _redirect_warning(part)
            elif part.kind == "assignment":
                # TODO: Handle assignments
                pass

        if not words:
            return CommandResult(stderr=warnings)

        try:
            result = await self._run_command(words, ctx)
        except ExitCommandError as e:
            if warnings:
                e.result = _joined([CommandResult(stderr=warnings), e.result or CommandResult()])
            raise
        return replace(result, stderr=warnings + result.stderr) if warnings else result

    async def _run_command(self, words: list[str], ctx: CommandContext[Any]) -> CommandResult:
        """Run a command from its name and arguments.

        Args:
            words: Command name, followed by its arguments
            ctx: Command context

        Returns:
            Result of command execution
        """
        cmd_name = words[0]
        raw_args = words[1:]
        # Get the command
        command = self.store.get_command(cmd_name)
        if not command:
            stderr = f"Unknown command: {cmd_name}"
            return CommandResult(stderr=stderr, exit_code=127)  # std "command not found" exit code
        # bashlex already did the shell parsing, now we just need to
        # separate --flag value pairs from positional arguments
        if command.raw_args:
            args, kwargs = list(raw_args), {}
        else:
            flags = bool_flags(command.get_callable())
            parsed = split_args(raw_args, strict=False, flags=flags)
            args, kwargs = parsed.args, parsed.kwargs

        # Execute with stdin from context
        try:
            result = await command.execute(ctx, args, kwargs)
            return _normalize_result(result)
        except ExitCommandError:
            raise
        except CommandError as e:
            return CommandResult(stderr=str(e), exit_code=1)
        except Exception as e:  # noqa: BLE001
            return CommandResult(stderr=f"Error: {e}", exit_code=1)

    async def _execute_pipeline(
        self,
        node: bashlex.ast.node,
        ctx: CommandContext[Any],
    ) -> CommandResult:
        """Execute a pipeline (cmd1 | cmd2 | cmd3).

        Args:
            node: Pipeline AST node
            ctx: Command context

        Returns:
            Result of the last command in pipeline
        """
        # Extract commands from pipeline (skip pipe operators)
        commands = [p for p in node.parts if p.kind == "command"]  # ty: ignore[missing-attribute]
        if not commands:
            return CommandResult()

        # Execute pipeline, threading stdout through stdin
        current_stdin = ctx.stdin
        result = CommandResult()
        stderr: list[str] = []
        for cmd in commands:
            pipe_ctx = replace(ctx, stdin=current_stdin)
            try:
                result = await self._execute_command(cmd, pipe_ctx)
            except ExitCommandError as e:
                if e.result:
                    stderr.append(e.result.stderr)
                e.result = CommandResult(stderr="".join(stderr))
                raise
            # Each stdout feeds the next stdin; the last one is the pipeline's stdout
            current_stdin = result.stdout
            # stderr is not piped: every stage's errors reach the caller
            if result.stderr:
                stderr.append(result.stderr)
        # Exit code of the last command, as in a shell without `pipefail`
        exit_code = result.exit_code
        negations = [p for p in node.parts if p.kind == "reservedword" and p.word == "!"]  # ty: ignore[missing-attribute]
        if len(negations) % 2:
            exit_code = 0 if exit_code else 1
        return replace(result, stderr="".join(stderr), exit_code=exit_code)

    async def _execute_list(
        self,
        node: bashlex.ast.node,
        ctx: CommandContext[Any],
    ) -> CommandResult:
        """Execute a list (cmd1 && cmd2 || cmd3 ; cmd4).

        Unlike pipelines where stdout flows between commands, in a list
        each command's stdout is accumulated in the final result.

        Args:
            node: List AST node
            ctx: Command context

        Returns:
            Combined result with accumulated stdout/stderr
        """
        results: list[CommandResult] = []
        result = CommandResult()
        pending_operator: str | None = None

        for part in node.parts:  # ty: ignore[missing-attribute]
            if part.kind == "operator":
                pending_operator = part.op
            elif part.kind in ("command", "pipeline"):
                # Check if we should execute based on previous result and operator
                should_execute = True

                if pending_operator == "&&":
                    # Only execute if previous succeeded
                    should_execute = result.exit_code == 0
                elif pending_operator == "||":
                    # Only execute if previous failed
                    should_execute = result.exit_code != 0
                # For ";" or None, always execute

                if should_execute:
                    try:
                        result = await self._execute_node(part, ctx)
                    except ExitCommandError as e:
                        e.result = _joined([*results, e.result or CommandResult()])
                        raise
                    results.append(result)

                pending_operator = None

        return _joined(results)


def _joined(results: list[CommandResult]) -> CommandResult:
    """The output of all commands, with the exit code of the last executed one."""
    return CommandResult(
        stdout="".join(result.stdout for result in results),
        stderr="".join(result.stderr for result in results),
        exit_code=results[-1].exit_code if results else 0,
    )


def _redirect_warning(node: Any) -> str:
    """Warning for a redirection, which is not applied."""
    source = "" if node.input is None else node.input
    # The target is a word node, or a plain value for `2>&1` and `>&-`
    target = getattr(node.output, "word", node.output)
    return f"Warning: redirection ignored: {source}{node.type}{target}\n"


def _unsupported(node: bashlex.ast.node) -> str | None:
    """Error message if a node contains syntax the executor can't run."""
    match node.kind:  # ty: ignore[missing-attribute]
        case "command" | "operator" | "pipe" | "reservedword":
            return None
        case "pipeline" | "list":
            errors = (_unsupported(part) for part in node.parts)  # ty: ignore[missing-attribute]
            return next(filter(None, errors), None)
        case "compound":
            # For now, don't support compound commands (if/for/while)
            return "Compound commands (if/for/while) not supported"
        case kind:
            return f"Unknown node kind: {kind}"


def _normalize_result(result: Any) -> CommandResult:
    """Normalize command return value to CommandResult.

    Args:
        result: Return value from command execution

    Returns:
        Normalized CommandResult
    """
    if result is None:
        return CommandResult()
    if isinstance(result, CommandResult):
        return result
    if isinstance(result, str):
        return CommandResult(stdout=result)
    if isinstance(result, bool):  # before int: bool is an int subclass
        return CommandResult(exit_code=0 if result else 1)
    if isinstance(result, int):
        return CommandResult(exit_code=result)
    # For other types, convert to string
    return CommandResult(stdout=str(result))
