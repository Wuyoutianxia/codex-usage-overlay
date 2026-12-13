"""Launch once per foreground Codex window, without loading Qt or session data."""
import subprocess
import sys
import time
from pathlib import Path

import windows


def main():
    if not windows.claim_instance("watch"):
        return
    root = Path(__file__).resolve().parent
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
                    [sys.executable, str(root / "overlay.py"), "--follow-hwnd", str(hwnd)],
                    cwd=root)
                seen = target
        time.sleep(1)


if __name__ == "__main__":
    main()
