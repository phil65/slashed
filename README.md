# Slashed

[![PyPI License](https://img.shields.io/pypi/l/slashed.svg)](https://pypi.org/project/slashed/)
[![Package status](https://img.shields.io/pypi/status/slashed.svg)](https://pypi.org/project/slashed/)
[![Monthly downloads](https://img.shields.io/pypi/dm/slashed.svg)](https://pypi.org/project/slashed/)
[![Distribution format](https://img.shields.io/pypi/format/slashed.svg)](https://pypi.org/project/slashed/)
[![Wheel availability](https://img.shields.io/pypi/wheel/slashed.svg)](https://pypi.org/project/slashed/)
[![Python version](https://img.shields.io/pypi/pyversions/slashed.svg)](https://pypi.org/project/slashed/)
[![Implementation](https://img.shields.io/pypi/implementation/slashed.svg)](https://pypi.org/project/slashed/)
[![Releases](https://img.shields.io/github/downloads/phil65/slashed/total.svg)](https://github.com/phil65/slashed/releases)
[![Github Contributors](https://img.shields.io/github/contributors/phil65/slashed)](https://github.com/phil65/slashed/graphs/contributors)
[![Github Forks](https://img.shields.io/github/forks/phil65/slashed)](https://github.com/phil65/slashed/forks)
[![Github Issues](https://img.shields.io/github/issues/phil65/slashed)](https://github.com/phil65/slashed/issues)
[![Github Issues](https://img.shields.io/github/issues-pr/phil65/slashed)](https://github.com/phil65/slashed/pulls)
[![Github Watchers](https://img.shields.io/github/watchers/phil65/slashed)](https://github.com/phil65/slashed/watchers)
[![Github Stars](https://img.shields.io/github/stars/phil65/slashed)](https://github.com/phil65/slashed/stars)
[![Github Repository size](https://img.shields.io/github/repo-size/phil65/slashed)](https://github.com/phil65/slashed)
[![Github last commit](https://img.shields.io/github/last-commit/phil65/slashed)](https://github.com/phil65/slashed/commits)
[![Github release date](https://img.shields.io/github/release-date/phil65/slashed)](https://github.com/phil65/slashed/releases)
[![Github language count](https://img.shields.io/github/languages/count/phil65/slashed)](https://github.com/phil65/slashed)
[![Github commits this month](https://img.shields.io/github/commit-activity/m/phil65/slashed)](https://github.com/phil65/slashed)
[![Package status](https://codecov.io/gh/phil65/slashed/branch/main/graph/badge.svg)](https://codecov.io/gh/phil65/slashed/)
[![PyUp](https://pyup.io/repos/github/phil65/slashed/shield.svg)](https://pyup.io/repos/github/phil65/slashed/)

[Read the documentation!](https://phil65.github.io/slashed/)

A Python library for implementing slash commands with rich autocompletion support.

## Features

- Simple command registration system
- Rich autocompletion support with multiple providers
- Type-safe command and context handling:
  - Generic typing for context data
  - Type-checked command parameters
  - Safe data access patterns
- Built-in completers for:
  - File paths
  - Choice lists
  - Keyword arguments
  - Multi-value inputs
  - Callback based lists
  - Environment variables
- Extensible completion provider system
- Shell-style chaining of commands (`&&`, `||`, `;`, pipes)
- Modern Python features (requires Python 3.14+)
- UI framework integration:
  - Textual support
  - prompt_toolkit support
- Built-in help system


**Slashed** could be compared to cmd2, both providing interactive command systems with completion and history support,
but **Slashed** offers a modern async-first design with rich (generic) type hints, improved autocompletion,
and flexible UI framework integration for both terminal (prompt-toolkit) and TUI (Textual) applications.
Unlike cmd2's tight coupling to its own REPL, **Slashed** is framework-agnostic and provides multiple ways to define commands,
making it more adaptable to different application needs while maintaining a clean, type-safe API.

## Installation

```bash
pip install slashed
# optional integrations
pip install "slashed[textual]"         # Textual widgets and SlashedApp
pip install "slashed[prompt-toolkit]"  # prompt_toolkit completer
pip install "slashed[system_commands]" # /exec, /run, /processes, ... (psutil)
```

## Quick Example

```python
import asyncio
from dataclasses import dataclass

from slashed import SlashedCommand, CommandStore, CommandContext
from slashed.completers import ChoiceCompleter


# Define app state that will be available to commands
@dataclass
class AppState:
    greeting_count: int = 0


# Define a command with explicit parameters and typed context
class GreetCommand(SlashedCommand):
    """Greet someone with a custom greeting."""

    name = "greet"
    category = "demo"

    async def execute_command(
        self,
        ctx: CommandContext[AppState],
        name: str = "World",
        greeting: str = "Hello",
    ):
        """Greet someone.

        Args:
            ctx: Command context
            name: Who to greet
            greeting: Custom greeting to use
        """
        state = ctx.get_data()  # Type-safe access to app state
        state.greeting_count += 1
        await ctx.print(f"{greeting}, {name}! (Greeted {state.greeting_count} times)")

    def get_completer(self) -> ChoiceCompleter:
        """Provide name suggestions."""
        return ChoiceCompleter({
            "World": "Default greeting target",
            "Everyone": "Greet all users",
            "Team": "Greet the team",
        })


async def main():
    # Create store and register the command
    store = CommandStore()
    store.register_command(GreetCommand)

    # Create context with app state
    ctx = store.create_context(data=AppState())

    # Execute a command (no leading slash)
    await store.execute_command("greet Phil --greeting Hi", ctx)  # Hi, Phil! (Greeted 1 times)


asyncio.run(main())
```

## Command Definition Styles

Slashed offers two different styles for defining commands, each with its own advantages:

### Command Style (using Command class)

```python
from slashed import Command, CommandContext


def add_worker(ctx: CommandContext, worker_id: str, host: str = "localhost", port: int = 8080):
    """Add a worker to the pool."""
    print(f"Adding worker {worker_id} at {host}:{port}")


# Usage string is auto-generated from function signature
cmd = Command(
    add_worker,
    name="add-worker",
    description="Add a worker to the pool",
    category="workers",
)
# cmd.usage will be: "<worker_id> [--host <value>] [--port <value>]"
```

#### Advantages:
- Type-safe argument parsing with automatic validation
- Auto-generated usage strings from function signatures
- Works with any callable (functions, methods, lambdas)
- Smart context injection (only passed if function expects it)
- Better error messages for missing/invalid arguments
- Quick to create without inheritance
- All configuration in one place
- Easier to create commands dynamically

### Declarative Style (using SlashedCommand)

```python
from slashed import SlashedCommand, CommandContext


class AddWorkerCommand(SlashedCommand):
    """Add a worker to the pool."""

    name = "add-worker"
    category = "workers"

    async def execute_command(
        self,
        ctx: CommandContext,
        worker_id: str,  # required parameter
        host: str = "localhost",  # optional with default
        port: int = 8080,  # optional with default
    ):
        """Add a new worker to the pool.

        Args:
            ctx: Command context
            worker_id: Unique worker identifier
            host: Worker hostname
            port: Worker port number
        """
        await ctx.print(f"Adding worker {worker_id} at {host}:{port}")
```

#### Advantages:
- Type-safe parameter handling
- Automatic usage generation from parameters
- Help text generated from docstrings
- Better IDE support with explicit parameters
- More maintainable for complex commands
- Validates required parameters automatically
- Natural Python class structure
- Parameters are self-documenting

### When to Use Which?

Both styles now offer the same core capabilities (type-safe parsing, auto-generated usage, parameter validation). Choose based on your preference:

Use the **Command style** when:
- Creating simple commands with functions or methods
- Generating commands dynamically
- Working with existing functions/methods
- Prefer functional programming style
- Want minimal boilerplate

Use the **SlashedCommand style** when:
- Building complex commands that benefit from OOP structure
- Want to group related functionality in classes
- Need to override command behavior methods
- Prefer declarative class-based definitions
- Building a larger command hierarchy

### Arguments

Words are split like a shell does (quotes group words), but an apostrophe after a letter is
text: `/note don't worry, it's fine`. Positional words fill the
parameters in order; flags set a parameter by name (keyword-only parameters need them).
A positional-only parameter (before `/` in the signature) cannot be set by a flag.
With `**kwargs`, a flag of the same name instead supplies a separate keyword argument:

- `--port 9000` or `--port=9000`
- `--dry-run` sets a `dry_run: bool` parameter to true (dashes in a flag name map to
  underscores); `--no-dry-run` sets it to false. A `bool` flag takes the next word only
  if it is a boolean word: `--dry-run false`.
- `-p 9000` with a shorthand: `port: Annotated[int, Short("p")] = 8080`
- `--` ends flag parsing so following words starting with `-` or `--` are passed positionally (`say -- --hello`)

Values are converted to the annotated `int`, `float` or `bool` (`true`, `1`, `yes`, `on`
are true, `false`, `0`, `no`, `off` false, anything else is an error). For a union like
`int | str`, the first type which fits is used. A `Literal` only takes its choices, and a
`list`, `tuple` or `set` gets the value as its only item, or those of a repeated flag
(`--tag a --tag b`). For other types, the last one of a repeated flag counts. `/cmd --help`
shows the command's help unless the command has a `help` parameter itself.

### Alternative Registration Methods

#### Using the Command Decorator

```python
from importlib.util import find_spec

from slashed import CommandContext, CommandStore
from slashed.completers import PathCompleter

store = CommandStore()


@store.command(
    category="tools",
    usage="<pattern> [--type type]",
    completer=PathCompleter(files=True),
    condition=lambda: find_spec("sqlalchemy") is not None,
)
async def search(ctx: CommandContext, pattern: str, *, type: str = "any"):
    """Search for files in current directory."""
    await ctx.print(f"Searching for {pattern}")
```

#### Using add_command

```python
# Direct function
store.add_command(
    "search",
    search_func,
    category="tools",
    completer=PathCompleter(files=True),
)

# Import path
store.add_command(
    "query",
    "myapp.commands.database.execute_query",
    category="database",
    condition=lambda: find_spec("sqlalchemy") is not None,
)
```

An accepted completion is one argument: it is put in quotes if it contains spaces, quotes or
backslashes. For a completion of several arguments, a completer returns
`CompletionItem("--port 80", quote=False)`.

#### Using CommandRegistry

For cases where you need to define commands before initializing the store (e.g., in module-level code),
you can use `CommandRegistry` to collect commands and register them later:

```python
# commands.py
from importlib.util import find_spec

from slashed import CommandContext, CommandRegistry
from slashed.completers import PathCompleter

registry = CommandRegistry()


@registry.command(category="tools", completer=PathCompleter(files=True))
async def search(ctx: CommandContext, pattern: str):
    """Search for files in current directory."""
    await ctx.print(f"Searching for {pattern}")


@registry.command(category="tools", condition=lambda: find_spec("sqlalchemy") is not None)
async def query(ctx: CommandContext, sql: str):
    """Execute database query."""
    await ctx.print(f"Running query: {sql}")


# app.py
from slashed import CommandStore
from .commands import registry

store = CommandStore()
registry.register_to(store)  # Register all collected commands
```


## Generic Context Example

```python
from dataclasses import dataclass
from slashed import Command, CommandStore, CommandContext


# Define your custom context data
@dataclass
class AppContext:
    user_name: str
    is_admin: bool


# Command that uses the typed context
async def admin_cmd(ctx: CommandContext[AppContext], action: str = "status"):
    """Admin-only command."""
    state = ctx.get_data()  # Type-safe access to context data
    if not state.is_admin:
        await ctx.print("Sorry, admin access required!")
        return
    await ctx.print(f"Welcome admin {state.user_name}! Running {action}")


# Create and register the command
admin_command = Command(
    admin_cmd,
    name="admin",
    description="Admin-only command",
    category="admin",
)

# Setup the store with typed context
store = CommandStore()
store.register_command(admin_command)

# Create context with your custom data
ctx = store.create_context(data=AppContext(user_name="Alice", is_admin=True))

# Execute command with typed context (inside an async function)
await store.execute_command("admin restart", ctx)
```

## Signal-Based Event System

A `CommandStore` has signals for command execution, output and changes to its commands. This makes it easy to track command usage, handle errors, and integrate with UIs.

```python
from slashed import CommandStore

store = CommandStore()


# Monitor command execution
@store.command_executed.connect
def on_command_executed(event):
    """Handle command execution results."""
    if event.success:
        print(f"Command '{event.command}' succeeded")
    else:
        print(f"Command '{event.command}' failed: {event.error}")


# Monitor command output
@store.output.connect
def on_output(message: str):
    """Handle command output."""
    print(f"Output: {message}")


# Monitor command registry changes
@store.command_events.added.connect
def on_command_added(name: str, command):
    print(f"New command registered: {name}")
```

### Available Signals

- `command_executed`: Emitted after command execution (success/failure)
- `output`: Emitted for all command output
- `command_events`: Changes to the registered commands: `added(name, command)`,
  `removed(name, command)` and `changed(name, old_command, new_command)`

Callbacks are plain (not async) functions, called in the order they were connected with all
arguments of the signal. `signal.disconnect(callback)` removes one; until then the store keeps
it alive.

The signal system provides a clean way to handle events without tight coupling, making it ideal for UI integration and logging.


## UI Integration Examples

Slashed provides integrations for both prompt_toolkit and Textual:

### Prompt Toolkit REPL

```python
from prompt_toolkit import PromptSession
from slashed import CommandStore
from slashed.prompt_toolkit_completer import PromptToolkitCompleter


async def main():
    """Run a simple REPL with command completion."""
    # Initialize command store
    store = CommandStore()
    await store.initialize()

    # Create session with command completion
    completer = PromptToolkitCompleter(store=store)
    session = PromptSession(completer=completer, complete_while_typing=True)

    print("Type /help to list commands. Press Ctrl+D to exit.")

    while True:
        try:
            text = await session.prompt_async(">>> ")
            if text.startswith("/"):
                await store.execute_command_with_context(text[1:])
        except EOFError:  # Ctrl+D
            break


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
```

## Type-Safe Context System

Slashed provides a powerful context system that automatically matches commands with their required context data based on type hints. This allows for type-safe access to application state while keeping commands decoupled from specific implementations.

### Basic Usage

```python
from dataclasses import dataclass
from slashed import SlashedCommand, CommandStore, CommandContext


# Define your contexts
@dataclass
class DatabaseContext:
    """Database connection context."""

    connection: str
    timeout: int = 30


@dataclass
class UIContext:
    """UI context."""

    theme: str = "dark"


# Commands specify their required context type
class QueryCommand(SlashedCommand):
    """Execute a database query."""

    name = "query"

    async def execute_command(
        self,
        ctx: CommandContext[DatabaseContext],  # Type hint determines required context
        query: str,
    ):
        db = ctx.get_data()  # Properly typed as DatabaseContext
        await ctx.print(f"Executing {query} with timeout {db.timeout}")


# Register contexts and commands
store = CommandStore()
store.register_command(QueryCommand)
store.register_context(DatabaseContext("mysql://localhost"))
store.register_context(UIContext("light"))

# Commands automatically get their matching context (inside an async function)
await store.execute_command_auto("query 'select * from users'")
```

Context matching reads the `ctx` annotation at runtime, so the context classes must be
importable from the command's module (not defined inside a function).

## Shell-Style Command Lines

`execute_shell` parses a command line with bashlex and runs the slash commands it contains,
supporting `&&`, `||`, `;` and pipes:

```python
ctx = store.create_context(data=AppState())
result = await store.execute_shell("greet Alice && greet Bob", ctx)
print(result.exit_code)
```

A command that asks to exit (`/exit`) raises an `ExitCommandError`, like with
`execute_command`; its `result` has the output of the commands before it.

Nothing is expanded: commands get variables (`$HOME`), command substitutions (`$(cmd)`), `~` and
`*` as they are typed. Assignments (`NAME=value`) are ignored. Redirections (`> file`,
`2>&1`) are not applied either: the command runs, with a warning in the `stderr` of the result.



### Textual App

```python
from dataclasses import dataclass

from slashed import ChoiceCompleter, CommandContext, SlashedCommand
from slashed.textual_adapter import SlashedApp
from textual.app import ComposeResult
from textual.containers import Container, VerticalScroll
from textual.widgets import Input, Label


@dataclass
class AppState:
    """Application state available to commands."""

    user_name: str


class GreetCommand(SlashedCommand):
    """Greet someone."""

    name = "greet"
    category = "demo"

    async def execute_command(self, ctx: CommandContext[AppState], name: str = "World"):
        state = ctx.get_data()
        await ctx.print(f"Hello, {name}! (from {state.user_name})")

    def get_completer(self) -> ChoiceCompleter:
        return ChoiceCompleter({"World": "Everyone", "Team": "The Team"})


class DemoApp(SlashedApp[AppState, None]):
    """App with slash commands and completion."""

    def compose(self) -> ComposeResult:
        # Command input with completion
        suggester = self.get_suggester()
        yield Container(Input(id="command-input", suggester=suggester))
        # Output areas
        yield VerticalScroll(id="main-output")
        yield Label(id="status")

        # Connect outputs to widgets
        self.bind_output("main", "#main-output", default=True)
        self.bind_output("status", "#status")


if __name__ == "__main__":
    state = AppState(user_name="Admin")
    app = DemoApp(data=state, commands=[GreetCommand])
    app.run()
```

Instead of `SlashedApp`, any Textual app can use the `CommandInput` and `CommandTextArea` widgets,
which come with their own command store (`widget.store`). As with `CommandStore`, the system
commands (`/exec`, `/run`, `/ps`, `/sysinfo`, `/kill`, `/env`) are off by default; whoever can type
into the widget can use them. To enable them:

```python
from slashed.textual_adapter import CommandInput

command_input = CommandInput(output_id="main-output", enable_system_commands=True)
```

Both integrations support:
- Command completion
- Command history
- Typed context data
- Rich output formatting

Commands print plain text: brackets in a message are shown as they are. To style output, print
a `Markup` message, which `DefaultOutputWriter` reads as rich markup and the Textual widgets as
Textual markup. Escape text from elsewhere in it:

```python
from rich.markup import escape  # Textual: from textual.markup import escape
from slashed import CommandContext, Markup


async def show(ctx: CommandContext, title: str):
    await ctx.print(Markup(f"[bold green]{escape(title)}[/]"))
```


## Command Routing System

Slashed provides a flexible routing system that allows organizing commands into different contexts with explicit permissions:

```python
from dataclasses import dataclass
from slashed import Command, CommandContext, CommandRouter, CommandStore, DefaultOutputWriter


# Define contexts for different subsystems
@dataclass
class GlobalContext:
    """Global application context."""

    env: str = "production"


@dataclass
class DatabaseContext:
    """Database connection context."""

    connection: str
    timeout: int = 30


async def query(ctx: CommandContext[DatabaseContext], sql: str):
    """Run a database query."""
    await ctx.print(f"Running {sql} on {ctx.get_data().connection}")


# Create store and router
store = CommandStore()
await store.initialize()  # registers builtin commands like help
store.register_command(Command(query))
output = DefaultOutputWriter()
db_context = DatabaseContext("mysql://localhost")
router = CommandRouter[GlobalContext, DatabaseContext](
    global_context=GlobalContext(),
    commands=store,
)

# Add route with restricted commands
router.add_route(
    "db",
    db_context,
    description="Database operations",
    allowed_commands={"query", "migrate"},  # Only allow specific commands
)

# Execute commands with proper routing
await router.execute("help", output)  # Uses global context
await router.execute("@db query 'SELECT 1'", output)  # DB context: "Running SELECT 1 on ..."

# Temporary context switching
with router.temporary_context(db_context):
    await router.execute("query 'SELECT 1'", output)  # No prefix needed
```

Without `allowed_commands` a route allows every command, with an empty set none. The allow-list
also applies while the context of a route is active: other commands, like `help`, then run with
the global context.

The routing system provides:
- Route-specific command permissions
- Automatic context switching
- Command prefix completion (@db, @fs, etc.)
- Type-safe context handling
- Temporary context overrides
- Clear separation of subsystems

This makes it easy to organize commands into logical groups while maintaining type safety and proper access control.


## Documentation

For full documentation including advanced usage and API reference, visit [phil65.github.io/slashed](https://phil65.github.io/slashed).

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License - see the LICENSE file for details.
