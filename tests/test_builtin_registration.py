"""Builtin commands next to commands an app registered before."""

import pytest

from slashed import Command, CommandStore


async def test_own_commands_win_over_builtins():
    own_help = Command(lambda: None, name="help", description="Own help")
    own_env = Command(lambda: None, name="env", description="Own env")
    store = CommandStore(commands=[own_help, own_env], enable_system_commands=True)
    await store.initialize()
    assert store.get_command("help") is own_help
    assert store.get_command("env") is own_env
    assert store.get_command("exit") is not None
    assert store.get_command("exec") is not None


async def test_builtins_registered_before_initialize():
    store = CommandStore()
    store.register_builtin_commands()
    builtin_help = store.get_command("help")
    await store.initialize()
    assert store.get_command("help") is builtin_help


def test_registering_a_name_twice_still_fails():
    store = CommandStore()
    store.register_builtin_commands()
    with pytest.raises(ValueError, match="'help' already registered"):
        store.register_command(Command(lambda: None, name="help"))
