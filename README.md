# X-Monitor: NSDI '27 Artifact Evaluation

## Overview

X-Monitor is a monitoring agent for cloud-native services that leverages the eXpress Data Path (XDP) to achieve low-latency and low-interference monitoring at sub-second intervals.

This repository contains the source code and instructions for reproducing the key experimental results of our NSDI '27 paper **X-Monitor: Cloud-Native Agent for Sub-second Timescale Monitoring**.


## Contents

- [[For Artifact Evaluators] Access to testbed machines in our lab](#for-artifact-evaluators-access-to-testbed-machines-in-our-lab)
- [Experimental Environment](#experimental-environment)
- [Building the Software Stack (Optional)](#building-the-software-stack-optional)
- [1. Getting Started Instructions](#1-getting-started-instructions)
  - [1.1 Basic Functionality Test](#11-basic-functionality-test)
  - [1.2 Cleanup](#12-cleanup)
- [2. Detailed Instructions](#2-detailed-instructions)
  - [2.1 Artifact Claims](#21-artifact-claims)
  - [2.2 Before Running Experiments](#22-before-running-experiments)
  - [2.3 Reproducing Experimental Results](#23-reproducing-experimental-results)
    - [Claim 1 (Figures 4 and 5)](#-claim-1-traditional-monitoring-agents-cannot-achieve-low-latency-and-low-interference-monitoring)
    - [Claim 2 (Figures 8 and 9)](#-claim-2-x-monitor-achieves-low-latency-monitoring-at-sub-second-monitoring-intervals)
    - [Claim 3 (Figure 11)](#-claim-3-x-monitor-achieves-low-performance-interference-with-the-monitored-application-at-sub-second-monitoring-intervals)
- [Troubleshooting](#troubleshooting)

## [For Artifact Evaluators] Access to testbed machines in our lab

We provide the Artifact Evaluation Committee (AEC) with two preconfigured
bare-metal machines, the **Server** and the **Client**. Every command in this README runs on the Server, and the experiment
scripts reach the Client over SSH.

> [!IMPORTANT]
> To avoid interference, only one evaluator should use the testbed at a time
> throughout the artifact evaluation.

The testbed is reachable through Tailscale. Install [Tailscale](https://tailscale.com/download), then run:

```bash
# Linux
tailscale down
tailscale up \
    --auth-key=<AUTH_KEY_PROVIDED_BY_AUTHORS> \
    --accept-routes \
    --force-reauth \
    --hostname=aec-reviewer

# macOS
/Applications/Tailscale.app/Contents/MacOS/Tailscale down
/Applications/Tailscale.app/Contents/MacOS/Tailscale up \
    --auth-key=<AUTH_KEY_PROVIDED_BY_AUTHORS> \
    --accept-routes \
    --force-reauth \
    --hostname=aec-reviewer
```

These commands switch your Tailscale client to our network (tailnet). We share an auth key with the AEC separately.

> [!WARNING]
> Your device name is visible to the authors in our Tailscale
> admin console. To preserve your anonymity, set a neutral device name with
> `--hostname` as shown above, and do not use a name that identifies you.

We have registered evaluators' SSH public key on the Server.
Once you have joined the tailnet, you can log in with the corresponding
private key. To check access to our server machine:

```bash
$ ssh maruyama@frose.i.sslab.ics.keio.ac.jp cat /etc/os-release
PRETTY_NAME="Ubuntu 24.04.2 LTS"
NAME="Ubuntu"
...
```

All subsequent commands run on the **Server**.

## Experimental Environment

### ▪ System Architecture

The **Server** runs the monitored applications, such as memcached, and X-Monitor.
The **Client** generates the workload traffic with load generators and requests metrics over a separate network port.

```text
+-----------------------------------+         +-----------------------------+
| Server (running patched kernel)   |         | Client                      |
|                      +----------+ |         | +----------+                |
|                      | NIC      | |         | | NIC      |                |
| +----------------+   | +------+ | | 100 GbE | | +------+ | +------------+ |
| | Monitored      |-----| Port |=================| Port |---| Load       | |
| | application(s) |   | +------+ | |         | | +------+ | | generator  | |
| +----------------+   |          | |         | |          | +------------+ |
|   ^ reads metrics    |          | |         | |          |                |
| +----------------+   | +------+ | | 100 GbE | | +------+ | +------------+ |
| | X-Monitor      |-----| Port |=================| Port |---| Monitoring | |
| | (XDP)          |   | +------+ | |         | | +------+ | | client     | |
| +----------------+   |          | |         | |          | +------------+ |
|                      +----------+ |         | +----------+                |
+-----------------------------------+         +-----------------------------+
```

### ▪ Hardware and Software Specifications

Both machines run Ubuntu 24.04 LTS.

| Component | Server | Client |
| --- | --- | --- |
| CPU | 2 × Intel Xeon Gold 6330 (56 cores total) | 2 × Intel Xeon Gold 5418Y (48 cores total) |
| DRAM | 384 GiB DDR4 | 256 GiB DDR5 |
| NIC | Mellanox ConnectX-6 Dx | Mellanox ConnectX-6 Dx |
| Linux kernel | 6.8.12+ with X-Monitor patches | 6.8.0-31-generic |
| Software | X-Monitor, patched Memcached and Netdata | mutilate and monitoring clients |

The repository is organized as follows:

```text
X-Monitor/
├── vanilla/                  # Upstream sources as Git submodules
│   └── ...
├── patches/                  # Our changes to the upstream sources
│   ├── linux.patch           #   Metric registration and BPF helper
│   ├── llvm.patch            #   BPF backend
│   ├── memcached.patch       #   Registers Memcached metrics with the kernel
│   └── netdata.patch
├── src/
│   ├── xdp/                  # X-Monitor XDP programs
│   ├── monitoring-client/    # Monitoring clients for X-Monitor and Netdata (Client)
│   └── serverless-emulation/ # Microservice frontend, backends, and client
├── setup/
├── scripts/                  # Getting started, experiment, and cleanup scripts
├── figures/                  # Plotting scripts
└── data/                     # Stores experimental results
```

## Building the Software Stack (Optional)

> [!IMPORTANT]
> Artifact evaluators can skip this section. The provided machines are already set up,
> so proceed to the [Basic Functionality Test](#11-basic-functionality-test).

The [Manual Setup Guide](docs/setup.md) builds and installs the following
software.

- Server
  - Linux kernel with the X-Monitor patches
  - LLVM and Clang with a patched BPF backend
  - Memcached with the metric registration patch
  - Netdata with our patch, the baseline monitoring agent
  - Microservice frontend and backends
- Client
  - mutilate, the Memcached load generator
  - Monitoring clients for X-Monitor and Netdata
  - Microservice workload client

## 1. Getting Started Instructions

### 1.1 Basic Functionality Test

**Time:** 5–10 minutes<br>
**Goal:** Verify that X-Monitor can collect Memcached metrics. Use the Client to retrieve two counters and display them in the Server terminal.

Open two Bash terminals on the **Server**. In both terminals, run
`cd ~/X-Monitor`. Use **Terminal 1** for Steps ①–② and **Terminal 2**
for Steps ③–④ (which run commands on the Client over SSH).

> [!IMPORTANT]
> Use the dedicated testbed only. Starting X-Monitor replaces any XDP
> program on the monitoring port.

#### ① Start Memcached · `Terminal 1`

```bash
python3 scripts/getting_started.py server
```

> **Expected output** &nbsp; `Memcached is ready.` confirms that Memcached has registered its metrics with the kernel.

#### ② Start X-Monitor · `Terminal 1`

When you see `Memcached is ready.`, press <kbd>Enter</kbd> in the same
terminal to compile and attach the XDP program.

> **Expected output** &nbsp; `X-Monitor is ready.`

Once you see this message, leave the command running in **Terminal 1**
and switch to **Terminal 2** for Step ③.

<details>
<summary>Optional: Verify XDP attachment on the Server</summary>

To check that the XDP program is attached to the monitoring interface,
run the following command in **Terminal 2**.

```bash
ip link show dev enp23s0f0np0
```

> **Expected output** &nbsp; Look for a line like the following. The program ID may vary.
>
> ```text
> prog/xdp id 1724
> ```

</details>

#### ③ Run the Workload · `Terminal 2`

```bash
ssh xmonitor-client 'python3 ~/X-Monitor/scripts/getting_started.py workload'
```

On the Client, mutilate loads 10,000 records and issues reads for five seconds.

> **Expected output** &nbsp; Look for `Total QPS` in the workload summary.

When the shell prompt returns, run Step ④ in **Terminal 2**.

#### ④ Retrieve Metrics · `Terminal 2`

```bash
ssh xmonitor-client 'python3 ~/X-Monitor/scripts/getting_started.py metrics'
```

The Client sends one UDP request to X-Monitor.

> **Expected output** &nbsp; Two Memcached counters appear in **Terminal 2**.
>
> ```text
> total_items = 10000
> total_conns = 3
> ```
>
> The exact values may vary between runs.

Once both counters appear, return to **Terminal 1** for [Cleanup](#12-cleanup).

### 1.2 Cleanup

Press <kbd>Ctrl</kbd> + <kbd>C</kbd> in **Terminal 1** to detach
X-Monitor and stop Memcached. The Client commands exit on their own.

If a step fails, Terminal 1 closes unexpectedly, or cleanup does
not finish, see [Troubleshooting](#troubleshooting) before retrying.

## 2. Detailed Instructions

### 2.1 Artifact Claims

1. Traditional monitoring agents cannot achieve low-latency and low-interference monitoring (Figures 4 and 5).
2. X-Monitor achieves low-latency monitoring at sub-second monitoring intervals (Figures 8 and 9).
3. X-Monitor achieves low performance interference with the monitored application at sub-second monitoring intervals (Figure 11).

### 2.2 Before Running Experiments

#### ▪ Estimated Time

The estimates below cover one run of each claim on the provided testbed.
Human time covers launching commands, generating plots, and reviewing results.
Compute time includes startup, measurement, and cleanup.

| Claim | Figures | Human Time | Compute Time |
| --- | --- | ---: | ---: |
| [Claim 1](#-claim-1-traditional-monitoring-agents-cannot-achieve-low-latency-and-low-interference-monitoring) | 4 and 5 | ~5 min | ~10 min |
| [Claim 2](#-claim-2-x-monitor-achieves-low-latency-monitoring-at-sub-second-monitoring-intervals) | 8 and 9 | ~5 min | ~40 min |
| [Claim 3](#-claim-3-x-monitor-achieves-low-performance-interference-with-the-monitored-application-at-sub-second-monitoring-intervals) | 11 | ~5 min | ~45 min |
| **Total** | | **~15 min** | **~1 h 35 min** |

Monitoring latency takes about one minute of sampling per configuration
(1 for Claim 1, 24 for Claim 2). Monitoring interference uses five 40-second
trials per configuration (2 for Claim 1, 11 for Claim 3).

#### ▪ Running Experiments

Use one terminal on the **Server** in `~/X-Monitor`. The experiment scripts
use the same SSH alias as Steps ③–④ to start workloads and monitoring
clients on the **Client** automatically.

We recommend using `tmux` on the **Server** so experiments continue if
your SSH connection drops.

| Action | Command or keys |
| --- | --- |
| Start a session | `tmux new -s xmonitor` |
| Detach and leave the experiment running | Press <kbd>Ctrl</kbd> + <kbd>b</kbd>, release, then press <kbd>d</kbd> |
| Reattach after reconnecting to the Server | `tmux attach -t xmonitor` |

The scripts temporarily change NIC IRQ affinity on the Server and print
`Original IRQ affinity verified` after verifying its restoration.

#### ▪ Experimental Results

On the **Server**, each claim has its own results directory (`data/claimN/`)
and plot directory (`figures/out/claimN/`), where `N` is the claim number.

- **Monitoring latency** reruns overwrite the CSV files for the same configurations.
- **Monitoring interference** reruns create a new timestamped directory.
  The plotting script selects the newest run by default.
- **Plots** replace the corresponding PDFs when regenerated. Copy any CSVs
  and PDFs you want to keep before rerunning.

### 2.3 Reproducing Experimental Results

Each claim can be evaluated independently. Run the commands in order on the
**Server**. Wait for each measurement to finish successfully before plotting.

#### 🔷 Claim 1: Traditional monitoring agents cannot achieve low-latency and low-interference monitoring.

Measure Netdata with its default scheduling policy and a 100 ms interval.
Both experiments collect Memcached user metrics.

Run the latency experiment with 2,000 backends.

**Figure 4 · Monitoring latency** · `Run on Server`

```bash
python3 scripts/monitoring_latency.py --claim 1
./figures/draw_monitoring_latency.sh --claim 1
```

> **Expected results** &nbsp; Open `figures/out/claim1/fig4.pdf`. The complementary
> cumulative distribution function (CCDF) shows the fraction of requests
> whose latency exceeds each threshold. Look for a nonzero fraction at
> 100 ms, the monitoring interval. The rightmost marker shows the maximum
> observed latency.

Run Memcached alone and then with Netdata, without the backend workload.

**Figure 5 · Monitoring interference** · `Run on Server`

```bash
python3 scripts/monitoring_interference.py --claim 1
./figures/draw_monitoring_interference.sh --claim 1
```

> **Expected results** &nbsp; Open `figures/out/claim1/fig5.pdf`. Compare Netdata
> with **No Monitoring** (dashed line). Expect lower Memcached throughput
> (left) and higher 99th-percentile read latency (right), though tail latency
> can vary between runs. Bars show the mean of five trials and error bars
> show one sample standard deviation.

#### 🔷 Claim 2: X-Monitor achieves low-latency monitoring at sub-second monitoring intervals.

Compare X-Monitor against three Netdata configurations (default, nice −19,
and FIFO priority 99). All use a 100 ms monitoring interval.

**Figures 8 and 9 · Monitoring latency** · `Run on Server`

```bash
python3 scripts/monitoring_latency.py --claim 2
./figures/draw_monitoring_latency.sh --claim 2
```

Open `figures/out/claim2/monitoring-latency.pdf`. The top row shows kernel
metrics and the bottom row shows user metrics. From left to right, the
panels use 500, 1,000, and 2,000 backends.

> **Expected results** &nbsp; Compare the curves at the same percentile.
> A curve farther left indicates lower monitoring latency. X-Monitor should
> stay near the left edge across all six panels, even at 2,000 backends.
> Follow the breaks in the time axis to see Netdata's longest delays.

#### 🔷 Claim 3: X-Monitor achieves low performance interference with the monitored application at sub-second monitoring intervals.

Measure Memcached performance with and without monitoring for both kernel
and user metrics. Compare X-Monitor at 100 ms with Netdata at 1,000 ms
(default) and 100 ms (default, nice, and FIFO).

**Figure 11 · Monitoring interference** · `Run on Server`

```bash
python3 scripts/monitoring_interference.py --claim 3
./figures/draw_monitoring_interference.sh --claim 3
```

Open `figures/out/claim3/fig11.pdf`. From left to right, the panels show
throughput, average read latency, and 99th-percentile read latency.
Bars show the mean across five trials and error bars show one sample
standard deviation. The plotting command prints percentage changes
relative to **No Monitoring**.

> **Expected results** &nbsp; In both metric groups, X-Monitor's bars should
> remain close to the dashed baseline. Look for the clearest difference
> with Netdata at 100 ms in user metrics. A negative throughput change
> or a positive latency change indicates a slowdown. Use the error bars
> to judge how much the measurements vary across trials.

## Troubleshooting

### ▪ Interrupted experiments

If SSH disconnects and you were using tmux, [reattach to the session](#22-before-running-experiments)
to check whether the experiment is still running.

To stop a running test or experiment, press <kbd>Ctrl</kbd> + <kbd>C</kbd>
once in the terminal running the experiment (**Terminal 1** for the basic
test) and wait for cleanup to finish.

### ▪ Recover the testbed · `Run on Server`

If a test or experiment exits unexpectedly, XDP attachment fails, a
monitoring request times out, or cleanup fails, stop any remaining run
as described above. Then run the following command on the **Server**.

```bash
python3 scripts/cleanup.py
```

This stops experiment processes on both machines, detaches XDP from the
monitoring port, removes stale Memcached registrations, and restores any
pending IRQ affinity changes from the current boot.

Wait for `Cleanup complete.` before restarting the basic test from Step 1
or rerunning the failed measurement. If recovery fails or the problem
persists, please contact the authors.

