"""Base interfaces for the command system."""

from abc import ABC, abstractmethod
import annotationlib
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    MutableSequence,
    MutableSet,
    Sequence,
    Set as AbstractSet,
)
from dataclasses import dataclass, field
from enum import Enum
from functools import partial
import inspect
import shlex
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Literal,
    NewType,
    Protocol,
    TypeAliasType,
    TypeVar,
    Union,
    get_args,
    get_origin,
    get_type_hints,
)

from slashed.annotations import Short
from slashed.completion import CompletionProvider, is_apostrophe
from slashed.events import CommandOutputEvent, handle_event
from slashed.exceptions import CommandError


if TYPE_CHECKING:
    from slashed.store import CommandStore

type ConditionPredicate = Callable[[], bool]
type VisibilityPredicate[TContext] = Callable[[CommandContext[TContext]], bool]
type CommandFunc = Callable[..., Any] | Callable[..., Awaitable[Any]]


class OutputWriter(Protocol):
    """Interface for command output."""

    async def print(self, message: str) -> None:
        """Write a message to output."""
        ...


@dataclass
class CommandResult:
    """Result from command execution.

    This represents the output of a command that can be piped to another command.
    Separate from ctx.print() which is for user-facing status messages.

    Attributes:
        stdout: Standard output (data that can be piped)
        stderr: Standard error (error messages)
        exit_code: Exit code (0 = success, non-zero = failure)
    """

    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0

    def __bool__(self) -> bool:
        """Return True if command succeeded (exit_code == 0)."""
        return self.exit_code == 0


@dataclass
class CommandContext[TData]:
    """Context passed to command handlers.

    Type Parameters:
        TData: Type of the data available to commands. Access via get_data()
               for type-safe operations.
    """

    output: OutputWriter
    data: TData | None
    command_store: CommandStore
    metadata: dict[str, Any] = field(default_factory=dict)
    stdin: str = ""  # Input from pipe (previous command's stdout)

    async def print(self, message: str) -> None:
        """Write a message to output."""
        self.command_store.output.emit(message)
        if self.command_store.event_handler:
            event = CommandOutputEvent(context=self, output=message)
            await handle_event(self.command_store.event_handler, event)
        await self.output.print(message)

    def get_data(self) -> TData:
        """deprecated: Use context instead."""
        return self.context

    @property
    def context(self) -> TData:
        """Get context data, asserting it's not None.

        Returns:
            The context data

        Raises:
            RuntimeError: If data is None
        """
        if self.data is None:
            msg = "Context data is None"
            raise RuntimeError(msg)
        return self.data


@dataclass
class ParsedCommandArgs:
    """Arguments parsed from a command string."""

    args: list[str]
    kwargs: dict[str, str]


@dataclass
class ParsedCommand:
    """Complete parsed command."""

    name: str
    args: ParsedCommandArgs


type ExecuteFunc = Callable[[CommandContext[Any], list[str], dict[str, str]], Awaitable[None]]


class BaseCommand(ABC):
    """Abstract base class for commands."""

    name: str
    """Command name"""

    description: str
    """Command description"""

    category: str
    """Command category"""

    usage: str | None
    """Command usage"""

    _help_text: str | None
    """Optional help text"""

    raw_args: bool = False
    """Pass the words after the command name unparsed, as positional arguments.

    For commands forwarding an argv (``/exec git -C dir status``): no ``--flag value``
    parsing and no ``--help`` interception.
    """

    def get_callable(self) -> Callable[..., Any]:
        """The callable whose signature defines the command's parameters."""
        return self.execute

    def is_available(self) -> bool:
        """Check if command is available, for example if a package it needs is installed.

        Called once: `CommandStore.register_command` skips a command which isn't. Use
        `is_visible` for what changes later.
        """
        return True

    def is_visible(self, ctx: CommandContext[Any]) -> bool:
        """Check if command should be visible in command listings.

        Override to implement context-dependent visibility. This is called
        when listing commands to filter which ones should be shown to the user.

        Args:
            ctx: The command context, providing access to context data

        Returns:
            True if command should be listed, False to hide it
        """
        return True

    def get_completer(self) -> CompletionProvider | None:
        """Get completion provider for this command if supported."""
        return None

    def format_usage(self) -> str | None:
        """Format usage string."""
        if not self.usage:
            return None
        return f"Usage: /{self.name} {self.usage}"

    @property
    def help_text(self) -> str:
        """Get help text, falling back to description if not set."""
        return self._help_text or self.description

    @abstractmethod
    async def execute(
        self, ctx: CommandContext[Any], args: list[str], kwargs: dict[str, str]
    ) -> Any:
        """Execute the command with parsed arguments."""
        ...


class Command[TContext = Any](BaseCommand):
    """Concrete command that can be created directly.

    Type Parameters:
        TContext: Type of the context data. Defaults to Any for flexibility.
                  Use explicit type parameter for type-safe commands.

    Example:
        ```python
        # Untyped command (backward compatible)
        cmd = Command(my_func, name="test")

        # Typed command with context data type
        cmd: Command[MyContext] = Command(
            my_func,
            name="test",
        )
        ```
    """

    _execute_func: CommandFunc
    _visible: VisibilityPredicate[TContext] | None

    def __init__(
        self,
        execute_func: CommandFunc,
        *,
        name: str | None = None,
        description: str | None = None,
        category: str = "general",
        usage: str | None = None,
        help_text: str | None = None,
        completer: CompletionProvider | Callable[[], CompletionProvider] | None = None,
        condition: ConditionPredicate | None = None,
        visible: VisibilityPredicate[TContext] | None = None,
    ) -> None:
        """Initialize command.

        Args:
            execute_func: Function to execute command
            name: Optional command name (defaults to function name)
            description: Command description (defaults to function docstring)
            category: Command category
            usage: Optional usage string (auto-generated if None)
            help_text: Optional help text (defaults to description)
            completer: Optional completion provider or factory
            condition: Optional predicate to check command availability (once, when the
                command is registered)
            visible: Optional predicate to check command visibility in listings
        """
        self.name = name or getattr(execute_func, "__name__", "unknown").replace("_", "-")
        self.description = description or execute_func.__doc__ or "No description"
        self.category = category
        self.usage = usage or _generate_usage(execute_func)
        self._help_text = help_text or self.description
        self._execute_func = execute_func
        self._completer = completer
        self._condition = condition
        self._visible = visible

    def get_callable(self) -> Callable[..., Any]:
        """The wrapped function, whose signature defines the parameters."""
        return self._execute_func

    def is_available(self) -> bool:
        """Check if command is available based on condition."""
        if self._condition is not None:
            return self._condition()
        return True

    def is_visible(self, ctx: CommandContext[TContext]) -> bool:
        """Check if command should be visible based on visibility predicate."""
        if self._visible is not None:
            return self._visible(ctx)
        return True

    async def execute(
        self,
        ctx: CommandContext[TContext],
        args: list[str] | None = None,
        kwargs: dict[str, str] | None = None,
    ) -> Any:
        """Execute the command using provided function."""
        args = args or []
        kwargs = kwargs or {}

        call_args, coerced_kwargs = parse_args(self._execute_func, ctx, args, kwargs)
        result = self._execute_func(*call_args, **coerced_kwargs)

        if inspect.isawaitable(result):
            return await result
        return result

    @classmethod
    def from_raw(
        cls,
        func: Callable[[CommandContext[Any], list[str], dict[str, str]], Any | Awaitable[Any]],
        *,
        name: str | None = None,
        description: str | None = None,
        category: str = "general",
        usage: str | None = None,
        help_text: str | None = None,
        completer: CompletionProvider | Callable[[], CompletionProvider] | None = None,
        condition: ConditionPredicate | None = None,
        visible: VisibilityPredicate[Any] | None = None,
    ) -> Command[Any]:
        """Create a command from a raw-style function.

        Use this for functions that expect the traditional (ctx, args, kwargs) signature,
        such as when wrapping external command sources.

        Args:
            func: Function with signature (ctx, args: list[str], kwargs: dict[str, str])
            name: Optional command name (defaults to function name)
            description: Command description (defaults to function docstring)
            category: Command category
            usage: Optional usage string (none is generated)
            help_text: Optional help text
            completer: Optional completion provider or factory
            condition: Optional predicate to check command availability (once, when the
                command is registered)
            visible: Optional predicate to check command visibility

        Example:
            ```python
            async def handle_external(ctx, args, kwargs):
                await external_system.execute(args, kwargs)

            cmd = Command.from_raw(handle_external, name="external")
            ```
        """

        # Simple wrapper - execute() handles awaitable detection
        def wrapper(ctx: CommandContext[Any], /, *args: str, **kwargs: str) -> Any:
            return func(ctx, list(args), kwargs)

        # Preserve metadata for name/description inference
        wrapper.__name__ = getattr(func, "__name__", "unknown")
        wrapper.__doc__ = func.__doc__

        command = cls(
            wrapper,
            name=name,
            description=description,
            category=category,
            usage=usage,
            help_text=help_text,
            completer=completer,
            condition=condition,
            visible=visible,
        )
        if not usage:
            command.usage = ""  # Not generated from the parameters of the wrapper
        return command

    def get_completer(self) -> CompletionProvider | None:
        """Get completion provider."""
        match self._completer:
            case None:
                return None
            case CompletionProvider() as completer:
                return completer
            case Callable() as factory:
                return factory()
            case _:
                typ = type(self._completer)
                msg = f"Completer must be CompletionProvider or callable, not {typ}"
                raise TypeError(msg)


def _generate_usage(func: Callable[..., Any]) -> str:
    """Generate usage string from function signature."""
    usage_params = extract_usage_params(func)
    return " ".join(usage_params)


def extract_usage_params(func: Callable[..., Any], *, skip_first: bool = False) -> list[str]:
    """Extract usage parameters from a function's signature.

    Args:
        func: The function to extract usage from
        skip_first: If True, skip the first parameter (for methods with 'self')
    """
    sig = inspect.signature(func, annotation_format=annotationlib.Format.FORWARDREF)
    params = list(sig.parameters.items())

    if skip_first and params:
        params = params[1:]

    # Check if first parameter is a context
    if params and _is_context_param(params[0][0], func):
        params = params[1:]

    usage_params = []
    for name, param in params:
        if param.kind is param.VAR_POSITIONAL:
            usage_params.append(f"[{name} ...]")
        elif param.kind is param.VAR_KEYWORD:
            usage_params.append("[--name <value> ...]")
        elif param.default is not param.empty:
            usage_params.append(f"[--{name} <value>]")
        elif param.kind is param.KEYWORD_ONLY:
            usage_params.append(f"--{name} <value>")
        else:
            usage_params.append(f"<{name}>")
    return usage_params


class _RepeatedValue(str):
    """The last value of an option that is given several times, and all of them in ``words``."""

    __slots__ = ("words",)
    words: list[str]


def _add_option(kwargs: dict[str, str], key: str, value: str) -> None:
    if key in kwargs:
        previous = kwargs[key]
        words = previous.words if isinstance(previous, _RepeatedValue) else [previous]
        repeated = _RepeatedValue(value)
        repeated.words = [*words, value]
        value = repeated
    kwargs[key] = value


_TRUE_WORDS = frozenset({"true", "1", "yes", "on"})
_FALSE_WORDS = frozenset({"false", "0", "no", "off"})


type _CollectionType = type[list[Any] | tuple[Any, ...] | set[Any] | frozenset[Any]]

_COLLECTIONS: dict[Any, _CollectionType] = {
    list: list,
    Sequence: list,
    MutableSequence: list,
    Collection: list,
    Iterable: list,
    tuple: tuple,
    set: set,
    AbstractSet: set,
    MutableSet: set,
    frozenset: frozenset,
}
"""Annotations of parameters which take several values -> what they get."""


def _unwrap_hint(hint: Any) -> Any:
    """The type itself for `Annotated[...]`, `NewType` and `type` aliases (also `Alias[int]`)."""
    while True:
        origin = get_origin(hint)
        if origin is Annotated:
            hint = get_args(hint)[0]
        elif isinstance(hint, NewType):
            hint = hint.__supertype__
        elif isinstance(hint, TypeAliasType):
            hint = _alias_value(hint)
        elif isinstance(origin, TypeAliasType) and all(
            isinstance(parameter, TypeVar) for parameter in origin.__type_params__
        ):
            types = dict(zip(origin.__type_params__, get_args(hint)))
            value = _alias_value(origin)
            if value in types:  # `type Same[T] = T`
                hint = types[value]
            elif parameters := getattr(value, "__parameters__", ()):
                hint = value[tuple(types.get(p, p) for p in parameters)]
            else:
                hint = value
        else:
            return hint


def _alias_value(alias: TypeAliasType) -> Any:
    # FORWARDREF: the alias may use names that only exist under TYPE_CHECKING
    return annotationlib.call_evaluate_function(
        alias.evaluate_value, annotationlib.Format.FORWARDREF
    )


def _collection_type(hint: Any) -> _CollectionType | None:
    """What a parameter gets which takes several values, None for other ones."""
    origin = get_origin(hint) or hint
    return _COLLECTIONS.get(origin) if isinstance(origin, type) else None


def _is_bool_hint(hint: Any) -> bool:
    """Whether a type hint is `bool` (also `Annotated[bool, ...]`, `bool | None`)."""
    hint = _unwrap_hint(hint)
    if hint is bool or hint == "bool":
        return True
    if get_origin(hint) is Union:  # Also `bool | None`
        return [_unwrap_hint(t) for t in get_args(hint) if t is not type(None)] == [bool]
    return False


def bool_flags(func: Callable[..., Any]) -> frozenset[str]:
    """Return the flag names of a function's `bool` parameters (without the dashes).

    For a parameter `dry_run: bool` that's `dry_run` and `dry-run`, plus its
    `Short` character. `split_args` lets these flags stand alone (`--dry-run`) and
    accepts `--no-dry-run`.
    """
    hints = _get_flag_hints(func)
    names = {name for name, hint in hints.items() if name != "return" and _is_bool_hint(hint)}
    flags = {key for name in names for key in (name, name.replace("_", "-"))}
    flags.update(char for char, name in _get_shorthand_map(func).items() if name in names)
    return frozenset(flags)


def _to_bool(value: str) -> bool:
    """Convert a boolean word (`true`, `no`, ...); ValueError for anything else."""
    if (word := value.lower()) in _TRUE_WORDS or word in _FALSE_WORDS:
        return word in _TRUE_WORDS
    msg = f"expected one of {', '.join(sorted(_TRUE_WORDS | _FALSE_WORDS))}"
    raise ValueError(msg)


def _coerce_value(value: str, annotation: Any, param_name: str) -> Any:  # noqa: PLR0911
    """Coerce a string value to its annotated type.

    Args:
        value: String value from command line
        annotation: Type annotation from function signature
        param_name: Parameter name (for error messages)

    Returns:
        Converted value, or original string if no conversion needed/possible

    Raises:
        CommandError: If conversion fails
    """
    # No annotation or already not a string
    if annotation is inspect.Parameter.empty or not isinstance(value, str):
        return value

    annotation = _unwrap_hint(annotation)
    origin = get_origin(annotation)
    if origin is Literal:
        return _coerce_literal(value, get_args(annotation), param_name)
    if origin is Union:  # Also `A | B`
        return _coerce_union(value, get_args(annotation), param_name)
    if collection := _collection_type(annotation):
        item_types = get_args(annotation) or (str,)
        if collection is tuple and len(item_types) > 1 and item_types[1] is not ...:
            return value  # `tuple[int, str]`: one word can't be all of its items
        words = value.words if isinstance(value, _RepeatedValue) else [value]
        return collection([_coerce_value(word, item_types[0], param_name) for word in words])

    try:
        # Handle basic types (check both type and string annotation for PEP 563 compatibility)
        if annotation is int or annotation == "int":
            return int(value)
        if annotation is float or annotation == "float":
            return float(value)
        if annotation is bool or annotation == "bool":
            return _to_bool(value)
        # For str or other complex types, return as-is
    except (ValueError, TypeError) as e:
        ann_name = (
            annotation
            if isinstance(annotation, str)
            else getattr(annotation, "__name__", str(annotation))
        )
        msg = f"Cannot convert '{value}' to {ann_name} for parameter '{param_name}': {e}"
        raise CommandError(msg) from e
    return value


def _coerce_literal(value: str, choices: tuple[Any, ...], param_name: str) -> Any:
    """Get the choice of a `Literal` a word stands for.

    Raises:
        CommandError: If it is none of the choices
    """
    words: list[str] = []
    for choice in choices:
        if choice is None:
            continue
        if isinstance(choice, bool):
            if value.lower() in (_TRUE_WORDS if choice else _FALSE_WORDS):
                return choice
            word = str(choice).lower()
        else:
            word = str(choice.value if isinstance(choice, Enum) else choice)
            if value == word:
                return choice
        words.append(word)
    msg = f"Invalid value '{value}' for parameter '{param_name}': expected one of {words}"
    raise CommandError(msg)


def _coerce_union(value: str, types: tuple[Any, ...], param_name: str) -> Any:
    """Convert a word to the first type of a union it fits.

    Raises:
        CommandError: If it fits none of them
    """
    types = tuple(_unwrap_hint(t) for t in types if t is not type(None))
    # Every word is a list of one item: only if nothing else takes it (`list[int] | int`),
    # or if there are several words
    several = isinstance(value, _RepeatedValue)
    types = tuple(sorted(types, key=lambda t: (_collection_type(t) is not None) != several))
    errors: list[CommandError] = []
    for typ in types:
        try:
            return _coerce_value(value, typ, param_name)
        except CommandError as e:
            errors.append(e)
    if len(errors) == 1:
        raise errors[0]
    names = " | ".join(t.__name__ if isinstance(t, type) else str(t) for t in types)
    msg = f"Cannot convert '{value}' to {names} for parameter '{param_name}'"
    raise CommandError(msg)


def _get_resolved_hints(func: Callable[..., Any]) -> dict[str, Any]:
    """Get resolved type hints, handling PEP 563 string annotations.

    Args:
        func: The function to get type hints from

    Returns:
        Dict mapping parameter names to resolved type hints
    """

    def resolve(target: Callable[..., Any]) -> dict[str, Any]:
        try:
            # FORWARDREF: one name that only exists under TYPE_CHECKING must not drop all hints
            return get_type_hints(
                target, include_extras=True, format=annotationlib.Format.FORWARDREF
            )
        except TypeError, NameError:
            return {}

    hints = resolve(func)
    if hints:
        return hints

    target = func
    while isinstance(target, partial):
        target = target.func
        if hints := resolve(target):
            break
    if not hints and not inspect.isroutine(target) and not inspect.isclass(target):
        hints = resolve(type(target).__call__)
    if not hints:
        return hints

    try:
        parameters = inspect.signature(
            func, annotation_format=annotationlib.Format.FORWARDREF
        ).parameters
    except TypeError, NameError, ValueError:
        return {}
    return {name: hint for name, hint in hints.items() if name in parameters or name == "return"}


def _get_flag_hints(func: Callable[..., Any]) -> dict[str, Any]:
    """Get hints for flags, excluding positional-only parameters."""
    hints = _get_resolved_hints(func)
    try:
        parameters = inspect.signature(
            func, annotation_format=annotationlib.Format.FORWARDREF
        ).parameters
    except TypeError, NameError, ValueError:
        return hints
    return {
        name: hint
        for name, hint in hints.items()
        if name not in parameters or parameters[name].kind != inspect.Parameter.POSITIONAL_ONLY
    }


def _get_shorthand_map(func: Callable[..., Any]) -> dict[str, str]:
    """Extract shorthand -> full_name mapping from Annotated hints.

    Args:
        func: The function to extract shorthand mappings from

    Returns:
        Dict mapping single-char shorthands to full parameter names
    """
    mapping: dict[str, str] = {}
    hints = _get_flag_hints(func)

    for param_name, hint in hints.items():
        if get_origin(hint) is Annotated:
            type_args = get_args(hint)
            for arg in type_args[1:]:  # Skip the actual type (first arg)
                if isinstance(arg, Short):
                    mapping[arg.char] = param_name
                    break  # Only one Short per parameter
    return mapping


def _expand_shorthand_kwargs(
    kwargs: dict[str, str],
    shorthand_map: dict[str, str],
) -> dict[str, str]:
    """Expand shorthand keys in kwargs to full parameter names.

    Args:
        kwargs: Original kwargs (may contain single-char keys)
        shorthand_map: Mapping from shorthand to full name

    Returns:
        New kwargs dict with expanded keys

    Raises:
        CommandError: If shorthand and full name both provided
    """
    expanded: dict[str, str] = {}
    for key, value in kwargs.items():
        if len(key) == 1 and key in shorthand_map:
            full_name = shorthand_map[key]
            if full_name in kwargs:
                msg = f"Argument '{full_name}' provided both as '-{key}' and '--{full_name}'"
                raise CommandError(msg)
            expanded[full_name] = value
        else:
            expanded[key] = value
    return expanded


def parse_args(
    func: Callable[..., Any],
    ctx: CommandContext[Any],
    args: list[str],
    kwargs: dict[str, str],
    *,
    skip_first: bool = False,
) -> tuple[list[Any], dict[str, Any]]:
    """Parse parameters and return positional and keyword arguments with type coercion.

    Args:
        func: The function to parse arguments for
        ctx: The command context
        args: Positional arguments from command line
        kwargs: Keyword arguments from command line
        skip_first: If True, skip the first parameter (for methods with 'self')

    Returns:
        Tuple of (positional_args, keyword_args) with values coerced to annotated types
    """
    # Get resolved type hints (handles 'from __future__ import annotations' and Annotated)
    type_hints = _get_resolved_hints(func)

    # Expand shorthand kwargs (e.g., -v -> --verbose) using Annotated[..., Short("v")]
    shorthand_map = _get_shorthand_map(func)
    kwargs = _expand_shorthand_kwargs(kwargs, shorthand_map)

    sig = inspect.signature(func, annotation_format=annotationlib.Format.FORWARDREF)
    params_list = list(sig.parameters.items())
    if skip_first and params_list:
        params_list = params_list[1:]
    parameters = dict(params_list)

    # Check if we need to pass context
    param_names = list(parameters.keys())
    has_ctx = param_names and _is_context_param(param_names[0], func)

    # Prepare parameters for matching, excluding context if present
    if has_ctx:
        ctx_param_name = param_names[0]
        parameters_for_matching = {k: v for k, v in parameters.items() if k != ctx_param_name}
        call_args: list[str | CommandContext[Any]] = [ctx]
    else:
        parameters_for_matching = parameters
        call_args = []

    keyword_parameters = {
        name: p
        for name, p in parameters_for_matching.items()
        if p.kind != inspect.Parameter.POSITIONAL_ONLY
    }

    # `--dry-run` names the parameter `dry_run`
    kwargs = _underscore_kwargs(kwargs, keyword_parameters)

    # Check for variadic parameters (*args, **kwargs)
    by_kind = {p.kind: name for name, p in parameters_for_matching.items()}
    var_positional = by_kind.get(inspect.Parameter.VAR_POSITIONAL)
    var_keyword = by_kind.get(inspect.Parameter.VAR_KEYWORD)

    # Get parameters BEFORE VAR_POSITIONAL (regular positional params)
    # and parameters AFTER VAR_POSITIONAL or a bare `*` (keyword-only params)
    pre_var_positional: list[tuple[str, inspect.Parameter]] = []
    post_var_positional: list[tuple[str, inspect.Parameter]] = []

    for name, param in parameters_for_matching.items():
        if name in (var_positional, var_keyword):
            continue  # Skip *args and **kwargs
        if param.kind == inspect.Parameter.KEYWORD_ONLY:
            post_var_positional.append((name, param))
        else:
            pre_var_positional.append((name, param))

    # When there's VAR_POSITIONAL, positional args after the pre_var params go to *args
    # Only check for too many args if there's no VAR_POSITIONAL
    if var_positional is None:
        max_positional = len(pre_var_positional)
        if len(args) > max_positional:
            param_names_list = [name for name, _ in pre_var_positional]
            msg = (
                f"Too many positional arguments. Expected at most {max_positional} "
                f"({param_names_list}), got {len(args)}"
            )
            raise CommandError(msg)

    # Check for conflicts - only for pre_var_positional params
    # Args beyond pre_var_positional count go to *args, not to keyword-only params
    num_regular_positional = min(len(args), len(pre_var_positional))
    positional_param_names = [
        name
        for name, _ in pre_var_positional[:num_regular_positional]
        if name in keyword_parameters
    ]
    conflicts = set(positional_param_names) & set(kwargs.keys())
    if conflicts:
        msg = f"Arguments provided both positionally and as keywords: {list(conflicts)}"
        raise CommandError(msg)

    # Check if required args are provided either as positional or keyword
    # For pre_var_positional params: only non-positional-only params can use kwargs
    # For post_var_positional params (keyword-only): MUST be provided as kwargs
    required_post = [
        name for name, p in post_var_positional if p.default == inspect.Parameter.empty
    ]

    missing_pre = [
        name
        for idx, (name, p) in enumerate(pre_var_positional)
        if p.default == inspect.Parameter.empty
        and len(args) <= idx
        and (name not in keyword_parameters or name not in kwargs)
    ]
    missing_post = [name for name in required_post if name not in kwargs]
    missing = missing_pre + missing_post

    if missing:
        msg = f"Missing required arguments: {missing}"
        raise CommandError(msg)

    # Validate keyword arguments exist in signature (skip if function has **kwargs)
    if var_keyword is None:
        for name in kwargs:
            if name not in keyword_parameters:
                msg = f"Unknown argument: {name}"
                raise CommandError(msg)

    # Coerce positional arguments to their annotated types
    # Args beyond pre_var_positional count go to *args and get its annotated type
    coerced_args: list[Any] = []
    for idx, arg_value in enumerate(args):
        if idx < len(pre_var_positional):
            param_name = pre_var_positional[idx][0]
        else:
            assert var_positional is not None  # else caught as too many
            param_name = var_positional
        annotation = type_hints.get(param_name, inspect.Parameter.empty)
        coerced_args.append(_coerce_value(arg_value, annotation, param_name))

    # Coerce keyword arguments to their annotated types (unknown ones to that of **kwargs)
    coerced_kwargs: dict[str, Any] = {}
    for name, value in kwargs.items():
        param_name = name if name in keyword_parameters else var_keyword
        annotation = type_hints.get(param_name or name, inspect.Parameter.empty)
        coerced_kwargs[name] = _coerce_value(value, annotation, name)

    # Add positional arguments and kwargs
    call_args.extend(coerced_args)
    return call_args, coerced_kwargs


def _underscore_kwargs(
    kwargs: dict[str, str],
    parameters: Mapping[str, inspect.Parameter],
) -> dict[str, str]:
    """Map dashed keys (``dry-run``) to the parameter they name (``dry_run``).

    Raises:
        CommandError: If both spellings are given
    """
    result: dict[str, str] = {}
    for key, value in kwargs.items():
        name = key.replace("-", "_")
        if key not in parameters and name != key and name in parameters:
            if name in kwargs:
                msg = f"Argument '{name}' provided both as '--{key}' and '--{name}'"
                raise CommandError(msg)
            key = name
        result[key] = value
    return result


def _is_argument_hint(hint: Any) -> bool:
    """Whether a type hint is for a value from the command line (`str`, `int | None`, ...)."""
    hint = _unwrap_hint(hint)
    if get_origin(hint) is Union:
        return all(_is_argument_hint(t) for t in get_args(hint) if t is not type(None))
    return (
        hint in (str, int, float, bool)
        or get_origin(hint) is Literal
        or _collection_type(hint) is not None
    )


def _is_context_param(param_name: str, func: Callable[..., Any] | None = None) -> bool:
    """Determine if a parameter is likely a context parameter.

    Uses type hints if available, falls back to name-based detection: a parameter named
    `ctx` or `context`, unless its type is that of an argument (`context: str`).
    """
    if func is not None:
        target = func
        while isinstance(target, partial):
            if param_name in target.keywords:
                return False
            target = target.func
        try:
            # FORWARDREF: a TYPE_CHECKING-only name in another annotation must not hide it
            if param_name in (hints := _get_resolved_hints(func)):
                hint = hints[param_name]
                # Check if type is CommandContext or a subclass/generic of it
                origin = getattr(hint, "__origin__", hint)
                if origin is CommandContext or (
                    isinstance(origin, type) and issubclass(origin, CommandContext)
                ):
                    return True
                if _is_argument_hint(hint):
                    return False
        except TypeError, AttributeError, NameError:
            # Handle cases where type hints can't be resolved
            pass

    # Fall back to name-based detection
    return param_name in ("ctx", "context")


def parse_command(cmd_str: str, *, flags: Collection[str] = ()) -> ParsedCommand:
    """Parse command string into name and arguments.

    Args:
        cmd_str: Command string without leading slash
        flags: Names of boolean flags, which need no value (see `bool_flags`)

    Returns:
        Parsed command with name and arguments

    Raises:
        CommandError: If command syntax is invalid
    """
    parts = split_words(cmd_str)
    if not parts:
        msg = "Empty command"
        raise CommandError(msg)

    return ParsedCommand(name=parts[0], args=split_args(parts[1:], flags=flags))


def split_words(text: str) -> list[str]:
    """Split a command line into words like a POSIX shell (quotes group words).

    Apostrophes are text, so natural-language arguments work: `note don't forget` gives
    `["note", "don't", "forget"]` (see `is_apostrophe`). A line with an unmatched single
    quote is split again with single quotes taken literally. Double quotes still group
    words then.

    Raises:
        CommandError: If the line can't be split (e.g. an unclosed double quote)
    """
    try:
        return shlex.split(_escape_apostrophes(text))
    except ValueError as e:
        error = e
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.quotes = '"'
    try:
        return list(lexer)
    except ValueError:
        msg = f"Invalid command syntax: {error}"
        raise CommandError(msg) from error


def _escape_apostrophes(text: str) -> str:
    result: list[str] = []
    quote = ""
    escaped = False
    for pos, char in enumerate(text):
        if escaped:
            escaped = False
        elif is_apostrophe(text, pos, quote):
            result.append(r"'\''" if quote else r"\'")
            continue
        elif char == "\\" and quote != "'":
            escaped = True
        elif char == quote:
            quote = ""
        elif not quote and char in {"'", '"'}:
            quote = char
        result.append(char)
    return "".join(result)


def split_args(
    words: list[str],
    *,
    strict: bool = True,
    flags: Collection[str] = (),
) -> ParsedCommandArgs:
    """Split command words into positional arguments and ``--flag value`` pairs.

    Long flags take their value from the next word or after ``=`` (``--count=3``),
    short flags (``-x``) from the next word. Boolean flags (``flags``) take the next
    word only if it is a boolean word (``true``, ``no``, ...): ``--force`` alone
    means ``true``, ``--no-force`` means ``false``. A bare ``--`` ends flag parsing
    and treats all remaining words as positional arguments. If a flag is repeated, the last
    value counts, but a parameter for a list gets all of them.

    Args:
        words: The words after the command name
        strict: Raise for a flag without a value; otherwise keep it as a positional
            argument
        flags: Names of boolean flags (without dashes, see `bool_flags`)

    Raises:
        CommandError: If ``strict`` and a flag has no value
    """
    args: list[str] = []
    kwargs: dict[str, str] = {}
    i = 0
    while i < len(words):
        part = words[i]
        if part == "--":
            args.extend(words[i + 1 :])
            break
        is_long = part.startswith("--")
        if is_long and "=" in part:
            # Long-form argument with inline value: --name=value
            key, _, value = part[2:].partition("=")
            _add_option(kwargs, key, value)
            i += 1
        elif is_long or (part.startswith("-") and len(part) == 2 and part[1].isalpha()):  # noqa: PLR2004
            # --name value / -x value (short flags are stored with their single char key)
            key = part[2:] if is_long else part[1:]
            negated = key[3:] if is_long and key[:3] in {"no-", "no_"} else None
            if key in flags:
                # --force / --force false
                after = words[i + 1].lower() if i + 1 < len(words) else None
                takes_next = after in _TRUE_WORDS or after in _FALSE_WORDS
                kwargs[key] = words[i + 1] if takes_next else "true"
                i += 2 if takes_next else 1
            elif negated is not None and negated in flags:
                kwargs[negated] = "false"
                i += 1
            elif i + 1 < len(words):
                _add_option(kwargs, key, words[i + 1])
                i += 2
            elif strict:
                msg = f"Missing value for argument: {part}"
                raise CommandError(msg)
            else:
                args.append(part)
                i += 1
        else:
            args.append(part)
            i += 1
    return ParsedCommandArgs(args=args, kwargs=kwargs)


if __name__ == "__main__":
    import asyncio

    from slashed import CommandStore, SlashedCommand

    async def command_example() -> None:
        async def test(ctx: CommandContext[Any], args: Any, kwargs: Any) -> None:
            print(f"Testing with {args} and {kwargs}")

        cmd = Command(test, name="test_fn")
        store = CommandStore()
        store.register_command(cmd)
        result = await store.execute_command_with_context(
            "test_fn --a 1 --b 2", output_writer=print
        )
        print(result)

    async def slashedcommand_example() -> None:
        def test(ctx: CommandContext[Any], a: str, b: str) -> None:
            print(f"Testing with {a} and {b}")

        class TestCommand(SlashedCommand):
            name = "test_fn"

            async def execute_command(self, ctx: CommandContext[None], a: str, b: str) -> None:
                print(f"Testing with {a} and {b}")

        store = CommandStore()
        store.register_command(TestCommand)
        result = await store.execute_command_with_context(
            "test_fn --a 1 --b 2",
            output_writer=print,
        )
        print(result)

    asyncio.run(slashedcommand_example())
