import argparse
from datetime import datetime
import subprocess
import time
import os
import itertools
import signal
import sys
import contextlib
import fcntl
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import resource
import shlex

import experiment_irq as irq

remote_host = "xmonitor-client"
ssh_options = shlex.split(os.environ.get("FIG10_SSH_OPTIONS", ""))
root_dir = Path(__file__).resolve().parent.parent
netdata_dir = root_dir / "vanilla/netdata"
netdata_config_dir = netdata_dir / "netdata-conf"
netdata_runtime_dir = netdata_dir / "netdata-runtime/19999"
memcached_dir = root_dir / "vanilla/memcached"
serverless_dir = root_dir / "src/serverless-emulation"
remote_serverless_dir = root_dir / "src/serverless-emulation"
remote_monitoring_client_dir = root_dir / "src/monitoring-client"
remote_mutilate_dir = root_dir / "vanilla/mutilate"
xmonitor_dir = root_dir / "src/xdp"
result_dir = "test-ae"
netdata_startup_wait_sec = 10
process_exit_timeout_sec = 10
local_processes = ("netdata", "frontend", "backend", "memcached")
# Linux process names are limited to 15 characters.
remote_processes = ("client", "client_x-monito", "client_netdata", "mutilate")


def progress(message):
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def describe_monitor(agent, mode, interval_ms, metric_type):
    if agent == "baseline":
        return "No monitoring"
    name = "X-Monitor" if agent == "xmonitor" else "Netdata"
    policy = {"nice": " (nice -19)", "fifo": " (FIFO 99)"}.get(mode, "")
    return f"{name} {interval_ms} ms{policy} | {metric_type.capitalize()} metrics"


@dataclass
class ExperimentConfig:
    backend_num: int
    agent: str              # "netdata" or "xmonitor"
    metric_type: str        # "kernel" or "user"
    netdata_mode: Optional[str] = None  # "default", "nice", "fifo"

    @property
    def name(self):
        parts = [
            self.agent,
            self.netdata_mode if self.netdata_mode else "normal",
            str(self.backend_num),
            self.metric_type,
        ]
        return "-".join(parts)

    @property
    def output_file(self):
        return f"{result_dir}/{self.name}.csv"

configs = []


for backend_num, metric_type in itertools.product(
    [500, 1000, 2000],
    ["kernel", "user"],
):
    configs.append(
        ExperimentConfig(
            backend_num=backend_num,
            agent="xmonitor",
            metric_type=metric_type,
        )
    )

for backend_num, metric_type, netdata_mode in itertools.product(
    [500, 1000, 2000],
    ["kernel", "user"],
    ["default", "nice", "fifo"],
):
    configs.append(
        ExperimentConfig(
            backend_num=backend_num,
            agent="netdata",
            metric_type=metric_type,
            netdata_mode=netdata_mode,
        )
    )


def set_nofile_limit(limit=10000):
    _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)

    if hard < limit:
        raise RuntimeError(
            f"Cannot set RLIMIT_NOFILE to {limit}: hard limit is {hard}"
        )

    resource.setrlimit(resource.RLIMIT_NOFILE, (limit, hard))


def prepare_netdata_runtime():
    for directory in ["log", "cache", "lib", "run"]:
        (netdata_runtime_dir / directory).mkdir(parents=True, exist_ok=True)

    memcached_config = netdata_config_dir / "go.d/memcached.conf"
    if not memcached_config.is_file():
        raise RuntimeError(f"Missing Netdata configuration: {memcached_config}")

def run_memcached():
    proc = subprocess.Popen(
        [
            "taskset",
            "-c",
            "0-1",
            "./memcached",
            "-l",
            "10.10.10.1",
            "-p",
            "11211",
            "-t",
            "4",
        ],
        cwd=memcached_dir,
    )

    return proc

def run_microservice_bench(config):
    backends = subprocess.Popen(
        ["./start_backend.sh", str(config.backend_num)],
        cwd=serverless_dir,
    )
    if backends.wait() != 0:
        raise subprocess.CalledProcessError(backends.returncode, backends.args)

    frontend_proc = subprocess.Popen(
        [
            "taskset",
            "-c",
            "0-1",
            "./frontend",
            str(config.backend_num),
            "test.csv",
        ],
        cwd=serverless_dir,
        stdout=subprocess.DEVNULL,  # The frontend also writes each sample to test.csv.
    )

    return frontend_proc

def run_netdata(config, interval_ms=100):
    prepare_netdata_runtime()

    if config.metric_type == "kernel":
        conf_name = "netdata-conf/netdata-kernel.conf"
    elif config.metric_type == "user":
        conf_name = "netdata-conf/netdata-god.conf"
    else:
        raise ValueError(f"unknown metric_type: {config.metric_type}")

    if config.netdata_mode == "default":
        env = os.environ.copy()
        env["MONITORING_INTERVAL"] = str(interval_ms)

        cmd = [
            "taskset",
            "-c",
            "0-1",
            "netdata",
            "-c",
            conf_name,
        ]

    elif config.netdata_mode == "nice":
        env = None

        cmd = [
            "sudo",
            "env",
            f"MONITORING_INTERVAL={interval_ms}",
            "taskset",
            "-c",
            "0-1",
            "nice",
            "-n",
            "-19",
            "netdata",
            "-c",
            conf_name,
        ]

    elif config.netdata_mode == "fifo":
        env = None

        cmd = [
            "sudo",
            "env",
            f"MONITORING_INTERVAL={interval_ms}",
            "taskset",
            "-c",
            "0-1",
            "chrt",
            "-f",
            "99",
            "netdata",
            "-c",
            conf_name,
        ]

    else:
        raise ValueError(f"unknown netdata_mode: {config.netdata_mode}")

    directory_options = {
        "config": netdata_config_dir,
        "log": netdata_runtime_dir / "log",
        "cache": netdata_runtime_dir / "cache",
        "lib": netdata_runtime_dir / "lib",
        "run": netdata_runtime_dir / "run",
    }
    directory_args = []
    for option, path in directory_options.items():
        directory_args.extend([
            "-W",
            "set",
            "directories",
            option,
            str(path),
        ])

    netdata_index = cmd.index("netdata")
    cmd.insert(netdata_index + 1, "-D")
    config_index = cmd.index("-c", netdata_index)
    cmd[config_index:config_index] = directory_args

    return subprocess.Popen(
        cmd,
        env=env,
        cwd=netdata_dir,
    )

def run_xmonitor(config):
    if config.metric_type == "kernel":
        script = "./xdp_kernel_indirectcopy.sh"
    elif config.metric_type == "user":
        script = "./xdp_user_indirectcopy.sh"
    else:
        raise ValueError(f"unknown metric_type: {config.metric_type}")

    subprocess.run(
        [script],
        cwd=xmonitor_dir,
        check=True,
    )

    return None

def remote_command(name, command, cwd):
    return f"cd {shlex.quote(str(cwd))} && exec {command}"


def ssh_command(command):
    return ["ssh", *ssh_options, remote_host, command]


def run_microservice_bench_client():
    proc = subprocess.Popen(
        ssh_command(remote_command("client", "./client", remote_serverless_dir)),
        stdout=subprocess.DEVNULL,
    )
    return proc

def run_mutilate():
    # load phase
    subprocess.run(
        ssh_command(
                f'cd "{remote_mutilate_dir}" && '
                'numactl --cpunodebind=0 --membind=0 '
                './mutilate '
                '-s 10.10.10.1:11211 '
                '-T 24 '
                '--records 10000 '
                '--loadonly'
        ),
        check=True,
    )

    # benchmark phase
    proc = subprocess.Popen(
        ssh_command(remote_command("mutilate", (
                'numactl --cpunodebind=0 --membind=0 '
                './mutilate '
                '-s 10.10.10.1:11211 '
                '-T 24 '
                '-c 1 '
                '-q 0 '
                '-u 0 '
                '-i exponential:1 '
                '-t 4000000 '
                '--noload '
                '--records 10000 '
                '--depth 1'
            ), remote_mutilate_dir)),
    )

    return proc

def run_monitoring_client(config):
    if config.agent == "netdata":
        cmd = f"./client_netdata {config.output_file}"
        metric_input = "0" if config.metric_type == "kernel" else "1"
        input_text = f"0.1\n{metric_input}\n"

    elif config.agent == "xmonitor":
        cmd = f"./client_x-monitor {config.output_file}"
        input_text = "0.1\n"

    else:
        raise ValueError(f"unknown agent: {config.agent}")

    client_cmd = f"mkdir -p {shlex.quote(result_dir)} && exec {cmd}"
    remote_cmd = remote_command(
        "monitor", f"sh -c {shlex.quote(client_cmd)}", remote_monitoring_client_dir
    )

    subprocess.run(
        ssh_command(remote_cmd),
        input=input_text,
        stdout=subprocess.DEVNULL,  # Interactive prompts from the monitoring client.
        text=True,
        check=True,
    )



def sync_results_to_local(local_result_dir):
    os.makedirs(local_result_dir, exist_ok=True)
    remote_result_dir = f"{remote_monitoring_client_dir}/{result_dir}/"

    subprocess.run(
        [
            "rsync",
            "-a",
            "-e",
            shlex.join(["ssh", *ssh_options]),
            f"{remote_host}:{remote_result_dir}",
            f"{local_result_dir}/",
        ],
        check=True,
    )


def reset_command(names, privileged=False):
    """Stop exact process names, then fail if any live process remains."""
    words = " ".join(shlex.quote(name) for name in names)
    sudo = "sudo -n " if privileged else ""
    return (
        "command -v pkill >/dev/null && command -v ps >/dev/null && "
        "command -v awk >/dev/null || exit 1; "
        + ("sudo -n true || exit 1; " if privileged else "") +
        f"for name in {words}; do {sudo}pkill -TERM -x -- \"$name\" || :; done; "
        "sleep 1; "
        f"for name in {words}; do {sudo}pkill -KILL -x -- \"$name\" || :; done; "
        "sleep 1; "
        f"for name in {words}; do "
        "if ps -e -o stat= -o comm= | awk -v name=\"$name\" "
        "'$1 !~ /^Z/ && $2 == name { found=1 } END { exit !found }'; "
        "then echo \"Failed to stop $name\" >&2; exit 1; fi; done"
    )


def reset_experiment(*, recovery=False):
    """Reset both hosts even when one of the individual steps fails."""
    try:
        _reset_hosts(recovery)
    except KeyboardInterrupt:
        # Ctrl+C may interrupt a reset command itself. Complete a fresh pass
        # before propagating the interrupt to the IRQ guard context.
        try:
            _reset_hosts(recovery)
        except KeyboardInterrupt:
            raise RuntimeError("Reset interrupted. Run python3 scripts/cleanup.py.") from None
        raise


def _reset_hosts(recovery):
    failures = []
    processes = local_processes + ("go.d.plugin",) if recovery else local_processes
    commands = [
        ("remote processes", ["ssh", *ssh_options, "-o", "ConnectTimeout=10",
                              remote_host, reset_command(remote_processes)], None),
        ("local processes", ["sh", "-c", reset_command(processes, True)], None),
        ("XDP", ["./off.sh"], xmonitor_dir),
    ]
    for label, cmd, cwd in commands:
        try:
            subprocess.run(cmd, cwd=cwd, check=True, timeout=30)
            if recovery and label == "local processes":
                for path in Path("/tmp").glob("xmon-memcached-*.id"):
                    path.unlink(missing_ok=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
            failures.append(f"{label}: {exc}")
    if failures:
        raise RuntimeError("Experiment reset failed: " + "; ".join(failures))


@contextlib.contextmanager
def experiment_session(require_sudo=True):
    """Prevent overlapping runs and clean up on SIGTERM/SIGHUP as on Ctrl-C."""
    lock = open("/tmp/xmonitor-fig10.lock", "w")
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another monitoring experiment is already running") from None
        old_handlers = {}
        def stop(signum, _frame):
            raise KeyboardInterrupt(f"received signal {signum}")
        try:
            for sig in (signal.SIGTERM, signal.SIGHUP):
                old_handlers[sig] = signal.signal(sig, stop)
            if require_sudo:
                subprocess.run(["sudo", "-v"], check=True)
            yield
        finally:
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)
    finally:
        lock.close()

def run_monitoring_agent(config):
    if config.agent == "netdata":
        return run_netdata(config)
    elif config.agent == "xmonitor":
        return run_xmonitor(config)
    else:
        raise ValueError(f"unknown agent: {config.agent}")

def wait_for_monitoring_agent_startup(config, *, wait_sec=netdata_startup_wait_sec):
    if config.agent == "netdata":
        time.sleep(wait_sec)

def run_one_experiment(config, placement, irq_dir):
    memcached_proc = None
    frontend_proc = None
    monitoring_agent_proc = None
    client_proc = None
    mutilate_proc = None
    try:
        reset_experiment()
        memcached_proc = run_memcached()
        frontend_proc = run_microservice_bench(config)
        monitoring_agent_proc = run_monitoring_agent(config)
        wait_for_monitoring_agent_startup(config)
        if monitoring_agent_proc is not None and monitoring_agent_proc.poll() is not None:
            raise RuntimeError(f"Netdata exited during startup: {monitoring_agent_proc.returncode}")
        client_proc = run_microservice_bench_client()
        mutilate_proc = run_mutilate()
        log = irq_dir / f"{config.name}.json"
        progress("Sampling monitoring latency (~60 s)")
        with irq.trial(*placement, memcached_proc, log, monitored=True):
            run_monitoring_client(config)
    finally:
        try:
            reset_experiment()
        finally:
            for proc in [mutilate_proc, client_proc, monitoring_agent_proc,
                         frontend_proc, memcached_proc]:
                if proc is not None:
                    try:
                        proc.wait(timeout=process_exit_timeout_sec)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        proc.wait(timeout=process_exit_timeout_sec)


def run_experiments(selected, output_dir):
    """Run under the experiment lock, restoring server IRQs before result transfer."""
    set_nofile_limit()
    irq_dir = output_dir / "irq" / datetime.now().strftime("%Y%m%d-%H%M%S")
    irq_dir.mkdir(parents=True)
    progress(f"IRQ snapshots: {irq_dir}")
    with irq.pinned(irq_dir) as placement:
        for index, config in enumerate(selected, 1):
            label = describe_monitor(config.agent, config.netdata_mode, 100, config.metric_type)
            progress(f"[{index}/{len(selected)}] {label} | {config.backend_num} backends")
            run_one_experiment(config, placement, irq_dir)


def main():
    global result_dir
    parser = argparse.ArgumentParser(description="Measure monitoring latency")
    parser.add_argument("--claim", type=int, choices=(1, 2),
                        help="1: Netdata 100 ms, user metrics, 2000 backends. 2: all conditions")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Check IRQ configuration without running")
    mode.add_argument("--restore", type=Path, metavar="ORIGINAL_JSON",
                      help="Restore IRQ affinity from the same boot and exit")
    args = parser.parse_args()
    if args.restore and args.claim:
        parser.error("Use --restore alone")

    selected = configs
    output_dir = root_dir / "data/fig10"
    result_dir = "test-ae"
    if args.claim:
        output_dir = root_dir / f"data/claim{args.claim}"
        result_dir = f"test-ae-claim{args.claim}"
    if args.claim == 1:
        output_dir /= "monitoring-latency"
        netdata = next(c for c in configs if c.name == "netdata-default-2000-user")
        selected = [netdata]
    if args.dry_run:
        irq.preview()
        print(f"{len(selected)} monitoring configurations, output: {output_dir}")
        for config in selected:
            print(config.name, "100 ms")
        return
    with experiment_session():
        if args.restore:
            irq.restore(args.restore)
            return
        title = f"Claim {args.claim} | " if args.claim else ""
        progress(f"{title}Monitoring latency | Configurations: {len(selected)}")
        run_experiments(selected, output_dir)
        progress("Copying latency CSVs from the Client")
        sync_results_to_local(output_dir)
        progress(f"Monitoring latency complete | Results: {output_dir}")


if __name__ == "__main__":
    main()
