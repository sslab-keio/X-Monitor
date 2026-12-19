"""Measure the impact of monitoring on Memcached throughput and read latency."""
import argparse
import json
import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import shlex
import socket
import subprocess
import time

import monitoring_latency as latency
import experiment_irq as irq

LOAD = "numactl --cpunodebind=0 --membind=0 ./mutilate -s 10.10.10.1:11211 -T 24"
PRELOAD = LOAD + " --records 10000 --loadonly"
BENCH = LOAD + " -c 1 -q 0 -u 0 -i exponential:1 -t 40 --noload --records 10000 --depth 1"
LATENCY = "avg std min p5 p10 p90 p95 p99".split()
NETDATA_STARTUP_WAIT_SEC = 20  # Allow go.d to publish the first Memcached chart.


@dataclass(frozen=True)
class Config:
    agent: str
    metric_type: str = "none"
    interval_ms: int = 0
    mode: str = ""

    @property
    def name(self):
        if self.agent == "baseline":
            return "baseline"
        return f"{self.agent}-{self.mode}-{self.interval_ms}ms-{self.metric_type}"

    @property
    def netdata_mode(self):
        return self.mode


def configurations():
    yield Config("baseline")
    for metric in ("user", "kernel"):
        for interval, mode in [(1000, "default"), (100, "default"),
                               (100, "nice"), (100, "fifo")]:
            yield Config("netdata", metric, interval, mode)
        yield Config("xmonitor", metric, 100, "indirectcopy")


def parse_mutilate(output):
    def fields(pattern):
        matches = list(re.finditer(pattern, output, re.MULTILINE))
        if len(matches) != 1:
            raise ValueError(f"Expected one mutilate result matching {pattern}")
        return matches[0].groups()

    qps, count, seconds = fields(r"^Total QPS = ([\d.]+) \((\d+) / ([\d.]+)s\)")
    if float(qps) <= 0 or abs(float(seconds) - 40) > 0.5:
        raise ValueError("Invalid throughput or incomplete 40 s measurement")
    read, = fields(r"^read[ \t]+([\d. \t]+)$")
    values = list(map(float, read.split()))
    if len(values) != len(LATENCY) or values[0] <= 0:
        raise ValueError("Invalid read latency row")
    misses, = fields(r"^Misses = (\d+)")
    skipped, = fields(r"^Skipped TXs = (\d+)")
    return dict(qps=float(qps), operations=int(count), seconds=float(seconds),
                misses=int(misses), skipped_tx=int(skipped),
                **{f"read_{k}_us": v for k, v in zip(LATENCY, values)})


def remote(command, cwd):
    return latency.ssh_command(f"cd {shlex.quote(str(cwd))} && exec {command}")


def mutilate(command, path):
    with path.open("w") as log:
        subprocess.run(remote(command, latency.remote_mutilate_dir), check=True,
                       stdout=log, stderr=subprocess.STDOUT, timeout=120)


def client_name(config):
    return "client_netdata" if config.agent == "netdata" else "client_x-monitor"


def check_client_builds(selected):
    # Old Fig. 10 binaries would treat --continuous as an output filename.
    for name in sorted({client_name(c) for c in selected if c.agent != "baseline"}):
        result = subprocess.run(remote(f"./{name}", latency.remote_monitoring_client_dir),
                                check=True, text=True, capture_output=True, timeout=15)
        if "--continuous" not in result.stdout:
            raise RuntimeError(f"Rebuild {name} on {latency.remote_host} for Fig. 11")


def start_client(config, log):
    name = client_name(config)
    inputs = f"{config.interval_ms / 1000:g}\n"
    if config.agent == "netdata":
        inputs += "0\n" if config.metric_type == "kernel" else "1\n"
    command = f"numactl --cpunodebind=1 --membind=1 ./{name} --continuous"
    with log.open("w") as stream:
        proc = subprocess.Popen(remote(command, latency.remote_monitoring_client_dir),
                                stdin=subprocess.PIPE, stdout=stream, text=True)
    proc.stdin.write(inputs)
    proc.stdin.close()
    return proc


def check_processes(procs):
    for name, proc in procs.items():
        if proc.poll() is not None:
            raise RuntimeError(f"{name} exited early ({proc.returncode})")


def wait_for_response(log, procs):
    # Require a fresh reply, not just an SSH process blocked waiting for UDP.
    previous = log.stat().st_size
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        check_processes(procs)
        if log.stat().st_size > previous:
            stamps = [float(t) for t in re.findall(r"response (\d+\.\d+)\n", log.read_text())]
            if stamps:
                if any(b - a > 5 for a, b in zip(stamps, stamps[1:])):
                    raise RuntimeError(f"Monitoring stalled, see {log}")
                return
        time.sleep(0.1)
    raise RuntimeError(f"No monitoring reply, check client build and {log}")


def start_xdp(config, pid):
    if config.metric_type == "user":
        # generate_xmon_ids.py reads all registrations, including stale files.
        expected = Path(f"/tmp/xmon-memcached-{pid}.id")
        if list(Path("/tmp").glob("xmon-memcached-*.id")) != [expected]:
            raise RuntimeError(f"Expected only {expected} for this Memcached instance")
    script = f"./xdp_{config.metric_type}_{config.mode}.sh"
    subprocess.run(["sh", "-e", script], cwd=latency.xmonitor_dir, check=True)


def load_memcached(procs, log):
    procs["memcached"] = latency.run_memcached()
    for _ in range(100):
        check_processes(procs)
        try:
            with socket.create_connection(("10.10.10.1", 11211), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    else:
        raise RuntimeError("Memcached did not start")
    mutilate(PRELOAD, log)


def start_monitoring(config, procs, monitor_log):
    if config.agent == "netdata":
        procs["netdata"] = latency.run_netdata(config, config.interval_ms)
        latency.wait_for_monitoring_agent_startup(config, wait_sec=NETDATA_STARTUP_WAIT_SEC)
    elif config.agent == "xmonitor":
        start_xdp(config, procs["memcached"].pid)
    check_processes(procs)
    if config.agent != "baseline":
        procs["monitor"] = start_client(config, monitor_log)
        wait_for_response(monitor_log, procs)


def stop_processes(procs):
    try:
        latency.reset_experiment()
    finally:
        for proc in procs.values():
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    procs.clear()


def run_config(config, out, repeats, summary, placement, *, restart_memcached=False):
    directory = out / config.name
    directory.mkdir()
    procs = {}
    monitor_log = directory / "responses.log"
    # User XDP embeds the registration ID of this particular Memcached process.
    reload_xdp = config.agent == "xmonitor" and config.metric_type == "user"
    try:
        latency.reset_experiment()
        for trial in range(1, repeats + 1):
            if restart_memcached and procs:
                check_processes(procs)
                if reload_xdp:
                    stop_processes(procs)
                else:
                    procs["memcached"].terminate()
                    procs["memcached"].wait(timeout=10)
                    del procs["memcached"]
            if "memcached" not in procs:
                load_log = f"load-{trial}.txt" if restart_memcached else "load.txt"
                load_memcached(procs, directory / load_log)
                if "monitor" not in procs:
                    if restart_memcached and reload_xdp:
                        monitor_log = directory / f"responses-{trial}.log"
                    start_monitoring(config, procs, monitor_log)
                else:
                    wait_for_response(monitor_log, procs)
            latency.progress(f"Trial {trial}/{repeats} | Measuring Memcached (40 s)")
            path = directory / f"run-{trial}.txt"
            with irq.trial(*placement, procs["memcached"], path, config.agent != "baseline"):
                mutilate(BENCH, path)
            check_processes(procs)
            if "monitor" in procs:
                wait_for_response(monitor_log, procs)
            result = parse_mutilate(path.read_text())
            row = dict(config=config.name, trial=trial, **result)
            writer = csv.DictWriter(summary, fieldnames=row.keys())
            if summary.tell() == 0:
                writer.writeheader()
            writer.writerow(row)
            summary.flush()
            latency.progress(
                f"  {result['qps'] / 1000:.2f} K QPS | "
                f"Avg {result['read_avg_us']:.1f} µs | P99 {result['read_p99_us'] / 1000:.3f} ms"
            )
            if result["misses"] or result["skipped_tx"]:
                latency.progress(f"  Warning: {result['misses']} misses, {result['skipped_tx']} skipped TXs")
    finally:
        stop_processes(procs)


def check_hosts():
    if subprocess.run(["pgrep", "-x", "memcached|frontend|backend|netdata|go.d.plugin"]).returncode != 1:
        raise RuntimeError("Server already busy")
    for nic in irq.NICS:
        link = subprocess.check_output(["ip", "-j", "link", "show", nic], text=True)
        if json.loads(link)[0].get("xdp"):
            raise RuntimeError(f"XDP already attached to {nic}")
    subprocess.run(latency.ssh_command(
        "pgrep -x 'client|mutilate|client_netdata|client_x-monito'; test $? -eq 1"),
        check=True, timeout=15)


def main():
    configs = {c.name: c for c in configurations()}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claim", type=int, choices=(1, 3),
                        help="1: baseline and Netdata 100 ms, user metrics. 3: all conditions")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--config", action="append", choices=configs)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--restore", type=Path, metavar="ORIGINAL_JSON",
                        help="Restore IRQ affinity from a Case B run and exit")
    parser.add_argument("--restart-memcached", action="store_true",
                        help="Restart and reload Memcached before each trial")
    args = parser.parse_args()
    if args.claim and (args.restore or args.config or args.restart_memcached or
                       args.repeats != 5):
        parser.error("Claim runs use fixed conditions and five trials. Only --dry-run is optional.")
    if args.restore:
        if args.dry_run or args.config or args.restart_memcached:
            parser.error("Use --restore alone")
        with latency.experiment_session():
            irq.restore(args.restore)
        return
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    base = latency.root_dir / "data/fig11"
    names = args.config or configs
    if args.claim == 1:
        base = latency.root_dir / "data/claim1/monitoring-interference"
        names = ["baseline", "netdata-default-100ms-user"]
    elif args.claim == 3:
        base = latency.root_dir / "data/claim3"
    selected = [configs[name] for name in dict.fromkeys(names)]
    if args.dry_run:
        irq.preview()
        print(f"{len(selected)} configurations, output: {base}")
        print(PRELOAD, BENCH, sep="\n")
        for config in selected:
            print(config.name, "x", args.repeats, "trials")
        print(f"Restart Memcached per trial: {args.restart_memcached}")
        return

    with latency.experiment_session():
        check_hosts()
        latency.set_nofile_limit()
        check_client_builds(selected)
        out = base / datetime.now().strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True)
        title = f"Claim {args.claim} | " if args.claim else ""
        latency.progress(f"{title}Monitoring interference | Configurations: {len(selected)} | "
                         f"Trials per configuration: {args.repeats}")
        latency.progress(f"Run directory: {out}")
        with irq.pinned(out, args.restart_memcached) as placement, \
                (out / "results.csv").open("w", newline="") as summary:
            for index, config in enumerate(selected, 1):
                label = latency.describe_monitor(config.agent, config.mode, config.interval_ms, config.metric_type)
                latency.progress(f"[{index}/{len(selected)}] {label}")
                run_config(config, out, args.repeats, summary, placement,
                           restart_memcached=args.restart_memcached)

        latency.progress(f"Monitoring interference complete | Results: {out / 'results.csv'}")


if __name__ == "__main__":
    main()
