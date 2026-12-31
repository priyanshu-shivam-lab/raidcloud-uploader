import subprocess

import pytest

from raidcloud import awake


def test_windows(monkeypatch):
    calls = []
    monkeypatch.setattr(awake.sys, "platform", "win32")
    monkeypatch.setattr(awake, "_set_windows_state", calls.append)
    k = awake.KeepAwake()
    k.start()
    k.stop()
    assert calls == [0x80000001, 0x80000000]


def test_mac(monkeypatch):
    started = []

    class Process:
        def __init__(self, args, **kw):
            started.append(args)

        def terminate(self):
            started.append("stopped")

        def wait(self, timeout):
            pass

    monkeypatch.setattr(awake.sys, "platform", "darwin")
    monkeypatch.setattr(awake.os, "getpid", lambda: 42)
    monkeypatch.setattr(subprocess, "Popen", Process)
    k = awake.KeepAwake()
    k.start()
    k.stop()
    k.stop()
    assert started == [["caffeinate", "-i", "-w", "42"], "stopped"]


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_failing_is_only_logged(monkeypatch, platform):
    def fail(*a, **k):
        raise OSError("no")

    monkeypatch.setattr(awake.sys, "platform", platform)
    monkeypatch.setattr(awake, "_set_windows_state", fail)
    monkeypatch.setattr(subprocess, "Popen", fail)
    k = awake.KeepAwake()
    k.start()
    k.stop()
