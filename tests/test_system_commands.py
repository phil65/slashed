"""Tests for built-in system commands (/exec, /ps, /kill)."""

import shlex
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from slashed import CommandStore
from slashed.builtin.system import ExecCommand, KillCommand, ProcessesCommand
from slashed.exceptions import CommandError


PYTHON = shlex.quote(sys.executable)


async def test_exec_prints_stdout_when_command_fails():
    out: list[str] = []
    store = CommandStore(commands=[ExecCommand()])
    ctx = store.create_context(None, output_writer=out.append)
    code = "print('FAILED test_login: expected 200, got 500'); raise SystemExit(1)"
    with pytest.raises(CommandError, match="exit code 1"):
        await store.execute_command(f"exec {PYTHON} -c {shlex.quote(code)}", ctx)
    assert len(out) == 1
    assert "FAILED test_login: expected 200, got 500" in out[0]


async def test_ps_handles_none_fields_from_access_denied(monkeypatch: pytest.MonkeyPatch):
    psutil = pytest.importorskip("psutil")
    fake_procs = [
        SimpleNamespace(info={"pid": 1, "name": None, "status": None, "memory_percent": None}),
        SimpleNamespace(
            info={"pid": 2, "name": "python", "status": "running", "memory_percent": 1.5}
        ),
        SimpleNamespace(
            info={"pid": 3, "name": "worker", "status": "sleeping", "memory_percent": None}
        ),
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(fake_procs))

    out: list[str] = []
    store = CommandStore(commands=[ProcessesCommand()])
    ctx = store.create_context(None, output_writer=out.append)

    await store.execute_command("ps", ctx)
    assert "| 2 | 1.5% | running | python |" in out[-1]
    assert "| 1 | - | - | - |" in out[-1]
    assert "| 3 | - | sleeping | worker |" in out[-1]

    await store.execute_command("ps --filter_by python", ctx)
    assert "python" in out[-1]
    assert "worker" not in out[-1]


async def test_kill_by_name_handles_none_process_name(monkeypatch: pytest.MonkeyPatch):
    psutil = pytest.importorskip("psutil")
    terminated: list[int] = []

    class _FakeProc:
        def __init__(self, pid: int, name: str | None) -> None:
            self.info: dict[str, Any] = {"pid": pid, "name": name}

        def terminate(self) -> None:
            terminated.append(self.info["pid"])

    fake_procs = [_FakeProc(1, None), _FakeProc(2, "target-app")]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(fake_procs))

    out: list[str] = []
    store = CommandStore(commands=[KillCommand()])
    ctx = store.create_context(None, output_writer=out.append)

    with pytest.raises(CommandError, match="No processes found"):
        await store.execute_command("kill no-such-name", ctx)
    assert terminated == []

    # Empty name must not match processes whose name is None
    with pytest.raises(CommandError, match="No processes found"):
        await store.execute_command('kill ""', ctx)
    assert terminated == []

    await store.execute_command("kill target-app", ctx)
    assert terminated == [2]
