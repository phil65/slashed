"""Context management for command system."""

import annotationlib
from dataclasses import dataclass
from functools import partial
import inspect
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    TypeAliasType,
    Union,
    get_args,
    get_origin,
    is_typeddict,
)

from slashed.base import CommandContext, _get_resolved_hints, _unwrap_hint
from slashed.log import get_logger


if TYPE_CHECKING:
    from collections.abc import Iterator

    from slashed.base import BaseCommand

logger = get_logger(__name__)


@dataclass
class ContextRegistration[T]:
    """Registration of a context type."""

    context_type: type[T]
    data: T
    metadata: dict[str, Any]


class ContextRegistry:
    """Registry for managing multiple context types.

    The registry allows registering different types of context data and automatically
    matches commands to their required context based on type hints.

    Example:
        ```python
        @dataclass
        class DatabaseContext:
            connection: Any
            timeout: int = 30

        class QueryCommand(BaseCommand):
            async def execute(
                self,
                ctx: CommandContext[DatabaseContext],
                args: list[str],
                kwargs: dict[str, str]
            ) -> None:
                db = ctx.get_data()
                # Use database connection...

        registry = ContextRegistry()
        registry.register(DatabaseContext(connection="..."))
        context = registry.match_command(QueryCommand())
        ```
    """

    _COMMAND_CONTEXT_TYPE: ClassVar[type] = CommandContext

    def __init__(self) -> None:
        """Initialize an empty context registry."""
        self._contexts: dict[type, ContextRegistration[Any]] = {}

    def register(
        self,
        data: object,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Register context data.

        Args:
            data: The context data to register
            metadata: Optional metadata associated with this context

        The type of the data becomes the key for lookup.
        """
        context_type = type(data)
        self._contexts[context_type] = ContextRegistration(
            context_type=context_type,
            data=data,
            metadata=metadata or {},
        )
        logger.debug("Registered context for type: %s", context_type.__name__)

    def unregister(self, context_type: type) -> None:
        """Unregister a context type.

        Args:
            context_type: The type to unregister

        Raises:
            KeyError: If the type is not registered
        """
        if context_type not in self._contexts:
            msg = f"No context registered for type {context_type.__name__}"
            raise KeyError(msg)
        del self._contexts[context_type]
        logger.debug("Unregistered context for type: %s", context_type.__name__)

    def get[T](self, context_type: type[T]) -> T:
        """Get context data by type.

        Args:
            context_type: The type of context to get

        Returns:
            The registered context data

        Raises:
            KeyError: If no context is registered for the type
        """
        if reg := self._contexts.get(context_type):
            assert isinstance(reg.data, context_type)
            return reg.data
        msg = f"No context registered for type {context_type.__name__}"
        raise KeyError(msg)

    def get_registration[T](self, context_type: type[T]) -> ContextRegistration[T]:
        """Get full context registration by type.

        Args:
            context_type: The type of context to get

        Returns:
            The context registration

        Raises:
            KeyError: If no context is registered for the type
        """
        if reg := self._contexts.get(context_type):
            return reg
        msg = f"No context registered for type {context_type.__name__}"
        raise KeyError(msg)

    def list_contexts(self) -> Iterator[ContextRegistration[Any]]:
        """List all registered contexts."""
        yield from self._contexts.values()

    def _extract_context_type(
        self,
        type_hint: Any,
    ) -> Any:
        """Extract the required context type from a type hint."""
        type_hint = _unwrap_hint(type_hint)
        logger.debug("Extracting type from hint: %r", type_hint)

        # Direct CommandContext[T]
        if hasattr(type_hint, "__origin__"):
            logger.debug("Has __origin__: %r", type_hint.__origin__)
            if type_hint.__origin__ is CommandContext:
                args = get_args(type_hint)
                logger.debug("CommandContext args: %r", args)
                if args:
                    return args[0]

        # Union types
        origin = get_origin(type_hint)
        logger.debug("Get_origin result: %r", origin)

        if origin is not None:  # Handle any kind of union
            args = get_args(type_hint)
            logger.debug("Union args: %r", args)
            for arg in args:
                if (extracted := self._extract_context_type(arg)) is not None:
                    return extracted

        return None

    def _get_context_types(self, command: BaseCommand) -> list[Any]:
        """Get the context types the context parameter of a command accepts."""
        ctx_param = _get_context_param_hint(command.get_callable())
        if ctx_param is None:
            logger.debug("Command %s has no typed context parameter", command.name)
            return []

        # Try to extract all possible types (for unions)
        if (origin := get_origin(ctx_param)) and origin is Union:
            return [
                typ
                for arg in get_args(ctx_param)
                if (typ := self._extract_context_type(arg)) is not None
            ]
        if (required_type := self._extract_context_type(ctx_param)) is not None:
            return [required_type]
        return []

    def accepts_any(self, command: BaseCommand) -> bool:
        """Whether a command takes `CommandContext[Any]`, so that every context fits."""
        return Any in self._get_context_types(command)

    def match_command(self, command: BaseCommand) -> ContextRegistration[Any] | None:
        """Find matching context for command based on signature.

        A command which takes `CommandContext[Any]` asks for no specific context, so
        none is matched.
        """
        possible_types = self._get_context_types(command)
        if Any in possible_types:
            return None

        # Try to find a match for any of the possible types
        for required_type in possible_types:
            for reg in self._contexts.values():
                if _is_instance(reg.data, required_type):
                    logger.debug(
                        "Found matching context %s for command %s",
                        reg.context_type.__name__,
                        command.name,
                    )
                    return reg

            logger.debug(
                "No matching context found for type %s (command: %s)",
                required_type,
                command.name,
            )

        return None


def _get_context_param_hint(target: Any) -> Any:
    """Resolve and unwrap the type hint of a callable's first parameter, if any."""
    params = _get_resolved_hints(target)
    if not params:
        return None

    try:
        sig = inspect.signature(target, annotation_format=annotationlib.Format.FORWARDREF)
    except TypeError, ValueError, NameError:
        return None

    param_names = list(sig.parameters)
    if param_names and param_names[0] == "self" and not inspect.ismethod(target):
        param_names = param_names[1:]
    if not param_names:
        return None

    ctx_name = param_names[0]
    curr: Any = target
    while isinstance(curr, partial):
        if ctx_name in curr.keywords:
            return None
        curr = curr.func

    return _unwrap_hint(params[ctx_name]) if ctx_name in params else None


def _is_instance(data: object, typ: Any) -> bool:
    """`isinstance` for all types a context can be annotated with.

    Type arguments aren't checked: a `dict[str, int]` or `TypedDict` can be any dict.
    """
    if isinstance(typ, TypeAliasType):
        return _is_instance(data, typ.__value__)
    origin = get_origin(typ)
    if origin is Union:  # Also `A | B`
        return any(_is_instance(data, arg) for arg in get_args(typ))
    if is_typeddict(origin or typ):
        return isinstance(data, dict)
    try:
        return isinstance(data, origin or typ)
    except TypeError:  # For example a TypeVar, or a protocol without `@runtime_checkable`
        return False
