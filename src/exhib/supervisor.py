"""Run the gallery's serving stack in one container: the processor
(``exhib watch``), static-web-server (SWS) and the web editor
(``exhib web``), supervised from here (``exhib serve``).

If one process exits, the others are stopped and this supervisor exits
with the same code, so Kubernetes restarts the pod instead of leaving a
half-dead gallery. SIGTERM and SIGINT are forwarded to all children.
"""

import signal
import subprocess
import sys
import time

from .watch import prepare_library

CHILDREN = [
    [sys.executable, "-m", "exhib", "watch"],
    ["static-web-server"],
    # The web editor (exhib.internal, behind authentik): drafts and the inbox only.
    [sys.executable, "-m", "exhib", "web"],
]


def terminate_all(processes: list[subprocess.Popen]) -> None:
    for proc in processes:
        if proc.poll() is None:
            proc.terminate()
    deadline = time.monotonic() + 10
    for proc in processes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> int:
    # Move old items before the editor accepts requests.
    prepare_library()
    processes = [subprocess.Popen(cmd) for cmd in CHILDREN]
    shutting_down = {"flag": False}

    def forward(signum, _frame):
        shutting_down["flag"] = True
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()

    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)
    signal.signal(signal.SIGCHLD, lambda _signum, _frame: None)

    while True:
        for proc in processes:
            code = proc.poll()
            if code is not None:
                terminate_all(processes)
                # A negative code is a signal. Report it as 128 + N, like a shell.
                return 128 - code if code < 0 else code
        signal.pause()
