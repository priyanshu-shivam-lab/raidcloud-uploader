"""Keep the computer awake during an upload. Failing to is not a reason to stop."""

import logging
import os
import subprocess
import sys

_log = logging.getLogger("raidcloud_uploader.raidcloud")

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


def _set_windows_state(state: int) -> None:
    import ctypes

    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(state))  # ty: ignore


class KeepAwake:
    """Call start and stop from the same thread: Windows remembers it per thread."""

    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None

    def start(self) -> None:
        try:
            if sys.platform.startswith("win"):
                _set_windows_state(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
            elif sys.platform == "darwin" and self._process is None:
                # -w: it also ends when this app does.
                self._process = subprocess.Popen(
                    ["caffeinate", "-i", "-w", str(os.getpid())]
                )
        except Exception as e:
            _log.warning("Cannot keep the computer awake: %s", type(e).__name__)

    def stop(self) -> None:
        try:
            if sys.platform.startswith("win"):
                _set_windows_state(_ES_CONTINUOUS)
            elif self._process is not None:
                process, self._process = self._process, None
                process.terminate()
                process.wait(timeout=2)
        except Exception as e:
            _log.warning("Cannot let the computer sleep again: %s", type(e).__name__)
