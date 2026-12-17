"""Fig. 10 and Fig. 11 on the Server. Pin both NICs to CPUs 0–1 without changing online CPUs."""
import contextlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

NICS = ("enp23s0f0np0", "enp23s0f1np1")
CPU = Path("/sys/devices/system/cpu")
IRQ = Path("/proc/irq")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
DATA = Path(__file__).resolve().parents[1] / "data"


def pending_snapshot():
    return DATA / f".pending-irq-{BOOT_ID.read_text().strip()}.json"


def check_online():
    actual = (CPU / "online").read_text().strip()
    if actual != "0-55":
        raise RuntimeError(f"Expected online CPUs 0-55, found {actual}")


def discover():
    """Match only completion vectors for the two experiment PCI devices."""
    result = {}
    lines = Path("/proc/interrupts").read_text().splitlines()
    for nic in NICS:
        device = Path("/sys/class/net") / nic / "device"
        pci = device.resolve(strict=True).name
        vectors = {p.name for p in (device / "msi_irqs").iterdir()}
        queues = list((device.parent / "queues").glob("rx-*"))
        found = set()
        for line in lines:
            irq = line.split(":")[0].strip()
            if irq not in vectors:
                continue
            match = re.fullmatch(r"mlx5_comp(\d+)@pci:" + re.escape(pci), line.split()[-1])
            if match:
                index = int(match[1])
                result[irq] = (nic, index, pci)
                found.add(index)
        if not queues or found != set(range(len(queues))):
            raise RuntimeError(f"{nic}: cannot match RX queues to completion IRQs")
    return result


def affinity(devices, file="smp_affinity_list"):
    return {irq: (IRQ / irq / file).read_text().strip() for irq in devices}


def verify(expected):
    actual = affinity(expected)
    effective = affinity(expected, "effective_affinity_list")
    bad = [irq for irq, cpu in expected.items()
           if actual[irq] != cpu or effective[irq] != cpu]
    if bad:
        raise RuntimeError(f"IRQ affinity mismatch for {bad}")


def snapshot(devices, expected, proc):
    check_online()
    verify(expected)
    if proc.poll() is not None:
        raise RuntimeError("Memcached exited during the trial")
    threads = {}
    for task in Path(f"/proc/{proc.pid}/task").iterdir():
        try:
            threads[task.name] = sorted(os.sched_getaffinity(int(task.name)))
        except ProcessLookupError:
            continue
    if not threads or any(mask != [0, 1] for mask in threads.values()):
        raise RuntimeError(f"Unexpected Memcached affinity: {threads}")
    lines = Path("/proc/interrupts").read_text().splitlines()
    cpus = lines[0].split()
    if cpus[:2] != ["CPU0", "CPU1"]:
        raise RuntimeError("Unexpected CPU columns in /proc/interrupts")
    counters = {nic: [0] * len(cpus) for nic in NICS}
    seen = set()
    for line in lines[1:]:
        irq, fields = line.split(":", 1)
        irq = irq.strip()
        if irq in devices:
            nic, index, pci = devices[irq]
            words = fields.split()
            if words[-1] != f"mlx5_comp{index}@pci:{pci}":
                raise RuntimeError("IRQ assignment changed")
            seen.add(irq)
            for i in range(len(cpus)):
                counters[nic][i] += int(words[i])
    if seen != devices.keys():
        raise RuntimeError("Missing completion IRQs")
    for line in Path("/proc/softirqs").read_text().splitlines()[1:]:
        name, counts = line.split(":")
        if name.strip() in ("NET_RX", "NET_TX"):
            counters[name.strip()] = list(map(int, counts.split()))
    return {"memcached_pid": proc.pid, "threads": threads, "cpus": cpus, "counters": counters}


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


@contextlib.contextmanager
def trial(devices, expected, proc, path, monitored):
    before = snapshot(devices, expected, proc)
    yield
    after = snapshot(devices, expected, proc)
    if before["cpus"] != after["cpus"]:
        raise RuntimeError("CPU topology changed")
    delta = {key: [b - a for a, b in zip(values, after["counters"][key])]
             for key, values in before["counters"].items()}
    save(path.with_suffix(".json"), dict(before=before, after=after, delta=delta))
    if any(value < 0 for counts in delta.values() for value in counts):
        raise RuntimeError("Interrupt counters reset during the trial")
    if not sum(delta[NICS[1]]):
        raise RuntimeError("No completion interrupts on the Memcached NIC")
    if monitored and not sum(delta[NICS[0]]):
        raise RuntimeError("No completion interrupts on the monitoring NIC")
    for nic in NICS:
        other = sum(delta[nic][2:])
        if other:
            raise RuntimeError(f"{nic}: {other} completion interrupts outside CPUs 0–1")


# Keep just the IRQ writes privileged. Closing stdin (including on parent
# death) releases the guard. Restoration needs no second sudo timestamp.
GUARD = r"""
mode=$1
shift
apply() {
    status=0
    for item do
        irq=${item%%:*}
        pair=${item#*:}
        cpu=${pair%%:*}
        if [ "$mode" = pin ]; then cpu=${pair#*:}; fi
        path=/proc/irq/$irq/smp_affinity_list
        if ! printf '%s\n' "$cpu" > "$path"; then status=1; fi
    done
    return "$status"
}
restore() {
    trap '' HUP INT TERM
    mode=restore
    apply "$@" || exit 1
}
if [ "$mode" = pin ]; then
    trap 'restore "$@"' EXIT
    trap 'exit 1' HUP INT TERM
    apply "$@" || exit 1
    echo ready
    read -r done || :
else
    restore "$@"
fi
"""


def assigned(devices):
    return {irq: str(index % 2) for irq, (_, index, _) in devices.items()}


def guard_command(devices, original, mode):
    target = assigned(devices)
    if original.keys() != devices.keys() or any(
            not re.fullmatch(r"[0-9]+", cpu) for cpu in original.values()):
        raise ValueError("Expected one original CPU per completion IRQ")
    return ["sudo", "-n", "/bin/sh", "-c", GUARD, "experiment-irq", mode,
            *(f"{irq}:{original[irq]}:{target[irq]}" for irq in devices)]


def wait_affinity(expected):
    for _ in range(30):
        try:
            verify(expected)
            return
        except RuntimeError:
            time.sleep(0.1)
    verify(expected)


def preflight():
    check_online()
    if subprocess.run(["pgrep", "-x", "irqbalance"]).returncode != 1:
        raise RuntimeError("irqbalance is active or its status is unknown")
    devices = discover()
    original = affinity(devices)
    verify(original)
    return devices, original


def preview():
    devices, _ = preflight()
    print("Case B: CPUs 0-55 online, Memcached and Netdata on CPUs 0-1, RSS unchanged")
    for nic in NICS:
        count = sum(device[0] == nic for device in devices.values())
        print(f"{nic}: {count} completion IRQs, even queues on CPU 0, odd on CPU 1")


@contextlib.contextmanager
def pinned(out, restart_memcached=False):
    pending = pending_snapshot()
    if pending.exists():
        raise RuntimeError("Unfinished IRQ recovery. Run python3 scripts/cleanup.py first.")
    devices, original = preflight()
    target = assigned(devices)
    save(out / "original.json", dict(devices=devices, affinity=original, cases="B",
                                     restart_memcached=restart_memcached, online="0-55",
                                     boot_id=BOOT_ID.read_text().strip()))
    save(out / "B-affinity.json", target)
    cmd = guard_command(devices, original, "pin")
    # Keep this run's snapshot available even if the driver is killed.
    # The experiment lock and exclusive link prevent replacing an outstanding snapshot.
    DATA.mkdir(parents=True, exist_ok=True)
    pending.hardlink_to(out / "original.json")
    # Ctrl+C targets the foreground process group. Let the guard restore on
    # stdin EOF after workload cleanup, even when the driver is interrupted.
    interrupted = False
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, start_new_session=True) as guard:
        try:
            if guard.stdout.readline().strip() != "ready":
                raise RuntimeError("IRQ setup failed")
            wait_affinity(target)
            yield devices, target
        except KeyboardInterrupt:
            print("Experiment interrupted.", flush=True)
            interrupted = True
        finally:
            guard.stdin.close()
            status = guard.wait()
            wait_affinity(original)
            pending.unlink()
            print("Original IRQ affinity verified", flush=True)
            if status:
                raise RuntimeError(f"IRQ guard exited with status {status}")
    if interrupted:
        print("Cleanup complete.", flush=True)
        # Never continue to sync or plot incomplete measurements.
        raise SystemExit(130)


def restore(path):
    saved = json.loads(path.read_text())
    if saved.get("cases") != "B" or saved.get("online") != "0-55":
        raise RuntimeError("Expected a Case B snapshot with CPUs 0-55 online")
    if saved.get("boot_id") != BOOT_ID.read_text().strip():
        raise RuntimeError("Snapshot is not from the current boot")
    devices = discover()
    if saved["devices"] != {k: list(v) for k, v in devices.items()}:
        raise RuntimeError("Saved NIC IRQ mapping differs from live mapping")
    original = saved["affinity"]
    pending = pending_snapshot()
    command = guard_command(devices, original, "restore")
    current = affinity(devices)
    if pending.exists():
        if not pending.samefile(path):
            raise RuntimeError("A different IRQ snapshot is pending. Run python3 scripts/cleanup.py.")
        target = assigned(devices)
        if any(cpu not in (original[i], target[i]) for i, cpu in current.items()):
            raise RuntimeError("IRQ affinity changed outside the experiment. Contact the authors.")
    if current != original:
        subprocess.run(command, check=True)
    wait_affinity(original)
    pending.unlink(missing_ok=True)
    print("Original IRQ affinity verified")
