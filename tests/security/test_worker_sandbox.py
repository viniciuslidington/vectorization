import socket
import subprocess
import sys

import pytest


@pytest.mark.skipif(
    sys.platform not in {"linux", "darwin"}, reason="supported worker OS"
)
def test_sec01_worker_keeps_its_streams_and_cannot_read_write_launch_or_use_network(
    tmp_path,
):
    private = tmp_path / "private.txt"
    private.write_bytes(b"synthetic private sentinel")
    output = tmp_path / "disallowed.txt"
    script = """
import errno
import socket
import subprocess
import sys
from pathlib import Path

from logo_vectorization._local_worker import restrict_worker

private, output = map(Path, sys.argv[1:3])
tcp_port, udp_port = map(int, sys.argv[3:])
restrict_worker()

def denied(operation):
    try:
        operation()
    except PermissionError as error:
        assert error.errno in {errno.EPERM, errno.EACCES}
    else:
        raise AssertionError("sandbox allowed a prohibited operation")

denied(private.read_bytes)
denied(lambda: output.write_bytes(b"unsafe"))

def connect():
    with socket.socket() as link:
        link.connect(("127.0.0.1", tcp_port))

def send_udp():
    with socket.socket(type=socket.SOCK_DGRAM) as link:
        link.sendto(b"probe", ("127.0.0.1", udp_port))

denied(connect)
denied(send_udp)
denied(lambda: subprocess.run([sys.executable, "-I", "-c", "pass"]))
sys.stdout.buffer.write(sys.stdin.buffer.read().upper())
"""
    with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        tcp.bind(("127.0.0.1", 0))
        tcp.listen(1)
        udp.bind(("127.0.0.1", 0))
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                script,
                str(private),
                str(output),
                str(tcp.getsockname()[1]),
                str(udp.getsockname()[1]),
            ],
            input=b"allowed streams",
            capture_output=True,
            cwd=tmp_path,
            env={},
            timeout=10,
            check=False,
        )
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout == b"ALLOWED STREAMS"
    assert not output.exists()


@pytest.mark.skipif(
    sys.platform not in {"linux", "darwin"}, reason="supported worker OS"
)
def test_sec01_cancellation_handle_terminates_sandboxed_subprocess_without_weakening_sandbox(
    tmp_path,
):
    import threading
    import time

    from logo_vectorization._local_worker import (
        CancellationHandle,
        WorkerCancelledError,
        cancellation_scope,
        run_worker_subprocess,
    )

    private = tmp_path / "private.txt"
    private.write_bytes(b"secret")
    script = """
import errno
import signal
import sys
import time
from pathlib import Path

from logo_vectorization._local_worker import restrict_worker

ignore_term = sys.argv[1] == "ignore"
private = Path(sys.argv[2])
restrict_worker()

try:
    private.read_bytes()
except PermissionError as err:
    assert err.errno in {errno.EPERM, errno.EACCES}
else:
    raise AssertionError("sandbox failed to block read")

if ignore_term:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)

sys.stdout.write("READY\\n")
sys.stdout.flush()
time.sleep(30)
"""
    for ignore_term in (False, True):
        handle = CancellationHandle(kill_grace_seconds=0.3)

        def trigger_cancel() -> None:
            time.sleep(0.25)
            handle.cancel()

        canceller = threading.Thread(target=trigger_cancel, daemon=True)
        canceller.start()
        started = time.monotonic()
        with cancellation_scope(handle):
            with pytest.raises(WorkerCancelledError):
                run_worker_subprocess(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        script,
                        "ignore" if ignore_term else "term",
                        str(private),
                    ],
                    cwd=tmp_path,
                    env={},
                    timeout=10,
                )
        elapsed = time.monotonic() - started
        canceller.join(timeout=2.0)
        assert elapsed < 2.0, f"Cancellation took too long: {elapsed:.2f}s"
