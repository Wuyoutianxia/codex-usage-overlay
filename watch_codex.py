"""Launch once per foreground Codex window, without loading Qt or session data."""
import subprocess
import sys
import time
from pathlib import Path

import windows


def main():
    if not windows.claim_instance("watch"):
        return
    frozen = getattr(sys, "frozen", False)
    root = Path(sys.executable if frozen else __file__).resolve().parent
    command = [sys.executable] if frozen else [sys.executable, str(root / "overlay.py")]
    seen = None
    child = None
    while True:
        hwnd = windows.foreground()
        if seen and windows.pid(seen[0]) != seen[1]:
            seen = None
        if child is not None and child.poll() is not None:
            child = None
        if not child and not seen and hwnd and windows.visible(hwnd):
            target = windows.codex_target(hwnd)
            if target and not windows.minimized(hwnd):
                child = subprocess.Popen(
                    [*command, "--follow-hwnd", str(hwnd)],
                    cwd=root)
                seen = target
        time.sleep(1)


if __name__ == "__main__":
    main()
