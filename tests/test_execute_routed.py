"""`CommandRouter.execute_routed` with different kinds of route contexts."""

from typing import Any

import pytest

from slashed import Command, CommandContext, CommandRouter, CommandStore


@pytest.mark.parametrize(
    ("global_context", "first", "second"),
    [
        ("global", {"db": 1}, ["fs"]),  # routes of different types
        ({"env": "test"}, {"db": 1}, {"fs": 1}),  # routes of the type of the global context
    ],
)
async def test_every_route_gets_its_context(global_context: Any, first: Any, second: Any):
    seen: list[Any] = []

    async def show(ctx: CommandContext[Any]) -> None:
        seen.append(ctx.data)

    router: CommandRouter[Any, Any] = CommandRouter(
        global_context, CommandStore(commands=[Command(show)])
    )
    router.add_route("db", first)
    router.add_route("fs", second)
    output = router.commands.create_context(None).output
    await router.execute_routed("@db show", output)
    await router.execute_routed("@fs show", output)
    assert seen == [first, second]
    parsed = router.parse_routed_command("@fs show")
    assert parsed.route is not None
    assert (parsed.route.prefix, parsed.command) == ("fs", "show")
