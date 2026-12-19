"""Run the X-Monitor Memcached example on the dedicated AE machines."""
import argparse
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

import monitoring_latency as latency


# Same application and monitoring endpoints as monitoring_latency.py and client_x-monitor.c.
MEMCACHED = ("10.10.10.1", 11211)
SERVER = ("10.0.0.1", 22222)
CLIENT = ("10.0.0.200", 22222)
REQUEST_SIZE = 7000


def wait_for_memcached(proc):
    registration = Path(f"/tmp/xmon-memcached-{proc.pid}.id")
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError("Memcached exited during startup.")
        if registration.is_file():
            try:
                with socket.create_connection(MEMCACHED, timeout=0.2):
                    return
            except OSError:
                pass
        time.sleep(0.1)
    raise RuntimeError("Memcached did not register its metrics and start listening.")


def attach(proc):
    # The ID generator reads every registration and writes into its own directory.
    expected = Path(f"/tmp/xmon-memcached-{proc.pid}.id")
    if proc.poll() is not None or list(Path("/tmp").glob("xmon-memcached-*.id")) != [expected]:
        raise RuntimeError("Expected exactly one live Memcached registration. Run cleanup.")
    with tempfile.TemporaryDirectory() as directory:
        for name in ("generate_xmon_ids.py", "memcached_metrics.h", "xmonitor_helpers.h",
                     "xdp_user_indirectcopy.c", "xdp_user_indirectcopy.sh"):
            shutil.copy(latency.xmonitor_dir / name, directory)
        # Keep the demo output concise, but show the full log if attachment fails.
        result = subprocess.run(
            ["sh", "-e", "./xdp_user_indirectcopy.sh"], cwd=directory,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        if result.returncode:
            sys.stderr.write(result.stdout)
            result.check_returncode()


def detach():
    subprocess.run(["./off.sh"], cwd=latency.xmonitor_dir, check=True)


def server():
    with latency.experiment_session():
        proc = latency.run_memcached()
        try:
            wait_for_memcached(proc)
            print("Memcached is ready.", flush=True)
            try:
                attach(proc)
                print("X-Monitor is ready.", flush=True)
                proc.wait()
                raise RuntimeError("Memcached exited unexpectedly.")
            finally:
                detach()
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


def cleanup():
    # Recovery after a lost session on the dedicated testbed.
    with latency.experiment_session():
        detach()
        subprocess.run(["sh", "-c", latency.reset_command(("memcached",), privileged=True)],
                       check=True)
        for path in Path("/tmp").glob("xmon-memcached-*.id"):
            path.unlink(missing_ok=True)
        print("Cleanup complete.")


def workload():
    host, port = MEMCACHED
    subprocess.run(["./mutilate", "-s", f"{host}:{port}", "--records", "10000",
                    "-u", "0", "-t", "5"], cwd=latency.remote_mutilate_dir,
                   check=True, timeout=60)


def metrics():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(5)
        sock.bind(CLIENT)
        sock.connect(SERVER)
        sock.send(bytes(REQUEST_SIZE))
        reply = sock.recv(65535)
    if len(reply) != REQUEST_SIZE:
        raise RuntimeError(f"Unexpected X-Monitor reply size ({len(reply)} bytes).")
    # The first two fields of struct stats in src/xdp/memcached_metrics.h.
    items, connections = struct.unpack_from("<QQ", reply)
    print(f"total_items = {items}")
    print(f"total_conns = {connections}")


def main():
    commands = {"server": server, "workload": workload, "metrics": metrics, "cleanup": cleanup}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=commands)
    args = parser.parse_args()
    try:
        commands[args.command]()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Getting Started failed: {exc}")


if __name__ == "__main__":
    main()
