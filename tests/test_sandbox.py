import os
import socket
import sys
import threading

import pytest

from evalbench.sandbox import launcher
from evalbench.sandbox.runner import SandboxBroken, run_python

# The network filter is a Linux seccomp program for x86-64 and arm64; elsewhere it is not installed.
filtered = pytest.mark.skipif(
    not (sys.platform.startswith("linux") and os.uname().machine in ("x86_64", "aarch64")),
    reason="the seccomp network filter covers Linux on x86-64 and arm64",
)


def test_runs_code_and_captures_output():
    r = run_python("print('hello')")
    assert r.ok and r.stdout == "hello\n"


def test_reports_failures():
    r = run_python("raise SystemExit(3)")
    assert r.exit_code == 3 and not r.ok


def test_wall_clock_timeout():
    r = run_python("while True:\n    pass", timeout=1)
    assert r.timed_out and not r.ok


def test_cannot_fork():
    r = run_python("import os\nos.fork()")
    assert not r.ok and ("BlockingIOError" in r.stderr or "Resource temporarily unavailable" in r.stderr)


def test_cannot_spawn_processes():
    r = run_python("import subprocess\nsubprocess.run(['true'])")
    assert not r.ok


def test_memory_is_capped():
    r = run_python("x = bytearray(1024 * 1024 * 1024)", memory_mb=128)
    assert not r.ok and "MemoryError" in r.stderr


def test_environment_is_empty(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    r = run_python("import os\nprint(sorted(os.environ))")
    assert "ANTHROPIC_API_KEY" not in r.stdout


def test_runs_in_a_fresh_directory():
    r = run_python("import os\nprint(os.getcwd())\nprint(os.listdir('.'))")
    cwd, listing = r.stdout.splitlines()
    assert "evalbench-" in cwd and sorted(eval(listing)) == ["main.py", "stderr", "stdout"]
    assert not os.path.exists(cwd), "the work directory is removed afterwards"


def test_output_is_truncated_keeping_head_and_tail():
    r = run_python("print('a' * 50000)\nprint('THE-END')")
    assert r.ok and "[output truncated]" in r.stdout and r.stdout.rstrip().endswith("THE-END") and len(r.stdout) < 9000


def test_endless_output_cannot_exhaust_memory():
    r = run_python("while True:\n    print('x' * 1000)", timeout=3)
    assert not r.ok and len(r.stdout) < 9000


@filtered
@pytest.mark.parametrize(
    "open_socket",
    [
        "socket.socket()",
        "socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)",
        "socket.socket(socket.AF_UNIX)",
        "socket.create_connection(('192.0.2.1', 80), timeout=2)",
    ],
)
def test_cannot_open_a_socket(open_socket):
    r = run_python(f"import socket\n{open_socket}\nprint('opened')")
    assert not r.ok and "opened" not in r.stdout
    assert "PermissionError: [Errno 1] Operation not permitted" in r.stderr


@filtered
def test_cannot_reach_a_server_that_is_listening_on_this_machine():
    """The proof that it is the sandbox saying no, not the network: a server is up on loopback,
    this process reaches it, and the same connection from inside the sandbox is refused."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        accepted = []
        threading.Thread(target=lambda: accepted.append(server.accept()[0]), daemon=True).start()
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            pass  # reachable from here
        r = run_python(f"import socket\nsocket.create_connection(('127.0.0.1', {port}), timeout=3)\nprint('connected')")
    assert not r.ok and "connected" not in r.stdout and "PermissionError" in r.stderr
    assert len(accepted) == 1, "only this test's own connection ever arrived"


@filtered
def test_cannot_open_a_socket_by_calling_the_kernel_directly():
    code = (
        "import ctypes, os\n"
        "libc = ctypes.CDLL(None, use_errno=True)\n"
        "nr = {'x86_64': 41, 'aarch64': 198}[os.uname().machine]\n"
        "print(libc.syscall(nr, 2, 1, 0), ctypes.get_errno())\n"  # socket(AF_INET, SOCK_STREAM, 0)
        "print(libc.syscall(425, 8, 0), ctypes.get_errno())\n"  # io_uring_setup, which can make sockets too
    )
    r = run_python(code)
    assert r.ok and r.stdout.split() == ["-1", "1", "-1", "1"], "both calls fail with EPERM"


@filtered
def test_urllib_cannot_fetch():
    r = run_python("import urllib.request\nurllib.request.urlopen('http://192.0.2.1/', timeout=2)")
    assert not r.ok and "Operation not permitted" in r.stderr


def test_code_that_needs_no_network_still_runs():
    r = run_python("import asyncio, socket\na, b = socket.socketpair()\na.send(b'x')\nprint(b.recv(1), asyncio.run(asyncio.sleep(0, 7)))")
    assert r.ok and r.stdout == "b'x' 7\n"


def test_a_filter_that_cannot_be_installed_runs_nothing(monkeypatch, tmp_path):
    """If the kernel refuses the filter the code is not run, and the run reports the sandbox as
    broken instead of blaming the answer."""
    broken = tmp_path / "launcher.py"
    broken.write_text(
        "import sys\n"
        f"sys.path.insert(0, {os.path.dirname(launcher.__file__)!r})\n"
        "import launcher\n"
        "def refuse():\n"
        "    raise OSError(22, 'refused for the test')\n"
        "launcher.deny_network = refuse\n"
        "launcher.main()\n"
    )
    monkeypatch.setattr("evalbench.sandbox.runner.LAUNCHER", broken)
    with pytest.raises(SandboxBroken, match="network filter could not be installed"):
        run_python("print('ran')")
