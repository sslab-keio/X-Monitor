# X-Monitor: NSDI '27 Artifact Evaluation

## Overview

X-Monitor is a monitoring agent for cloud-native services that leverages the eXpress Data Path (XDP) to achieve low-latency and low-interference monitoring at sub-second intervals.

This repository contains the source code and instructions for reproducing the key experimental results of our NSDI '27 paper **X-Monitor: Cloud-Native Agent for Sub-second Timescale Monitoring**.

Read the accepted paper [here](docs/xmonitor.pdf).

## Contents

- [[For Artifact Evaluators] Access to testbed machines in our lab](#for-artifact-evaluators-access-to-testbed-machines-in-our-lab)
- [Experimental Environment](#experimental-environment)
- [Building the Software Stack (Optional)](#building-the-software-stack-optional)
- [1. Getting Started Instructions](#1-getting-started-instructions)
  - [1.1 Basic Functionality Test (Kick-the-Tires)](#11-basic-functionality-test-kick-the-tires)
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
bare-metal machines, the **Server** and the **Client**. Run all experiment
commands on the Server. The scripts reach the Client over SSH.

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

Run the following commands on the **Server** unless otherwise noted.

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
> so proceed to the [Basic Functionality Test](#11-basic-functionality-test-kick-the-tires).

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

### 1.1 Basic Functionality Test (Kick-the-Tires)

**Time:** 5–10 minutes<br>
**Goal:** Verify that X-Monitor can collect Memcached metrics. Use the Client to retrieve two counters and display them in the Server terminal.

Open two Bash terminals on the **Server**. In both terminals, run
`cd ~/X-Monitor`. Use **Terminal 1** for Step ① and **Terminal 2**
for Steps ②–③ (which run commands on the Client over SSH).

> [!IMPORTANT]
> Use the dedicated testbed only. Starting X-Monitor replaces any XDP
> program on the monitoring port.

#### ① Start Memcached and X-Monitor · `Terminal 1`

```bash
python3 scripts/getting_started.py server
```

Once Memcached registers its metrics and starts listening, the script
automatically compiles and attaches the XDP program.

> **Expected output** &nbsp; Look for these two messages in order.
>
> ```text
> Memcached is ready.
> X-Monitor is ready.
> ```

When you see `X-Monitor is ready.`, leave the command running in **Terminal 1**
and switch to **Terminal 2** for Step ②.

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

#### ② Run the Workload · `Terminal 2`

```bash
ssh xmonitor-client 'python3 ~/X-Monitor/scripts/getting_started.py workload'
```

On the Client, mutilate loads 10,000 records and issues reads for five seconds.

> **Expected output** &nbsp; Look for `Total QPS` in the workload summary.

When the shell prompt returns, run Step ③ in **Terminal 2**.

#### ③ Retrieve Metrics · `Terminal 2`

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
> The exact values may vary between runs. Seeing both counters confirms
> that the Client retrieved Memcached metrics from X-Monitor.
> **This completes the kick-the-tires test.**

Return to **Terminal 1** for [Cleanup](#12-cleanup).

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

#### ■ Estimated Time

The estimates below cover one run of each claim on the provided testbed.
Human time covers launching commands, generating plots, and reviewing results.
Compute time includes startup, measurement, and cleanup.

| Claim | Figures | Human Time | Compute Time |
| --- | --- | ---: | ---: |
| [Claim 1](#-claim-1-traditional-monitoring-agents-cannot-achieve-low-latency-and-low-interference-monitoring) | 4 and 5 | ~5 min | ~10 min |
| [Claim 2](#-claim-2-x-monitor-achieves-low-latency-monitoring-at-sub-second-monitoring-intervals) | 8 and 9 | ~5 min | ~40 min |
| [Claim 3](#-claim-3-x-monitor-achieves-low-performance-interference-with-the-monitored-application-at-sub-second-monitoring-intervals) | 11 | ~5 min | ~45 min |
| **Total** | | **~15 min** | **~1 h 35 min** |

#### ■ Running Experiments

Run the experiment and plotting commands from `~/X-Monitor` in one terminal on the **Server**.
The scripts use SSH (`ssh xmonitor-client`) to start the workloads and
monitoring clients on the **Client** automatically.

> [!TIP]
> **Recommended: Start tmux with the command below.**
> It opens the three panes shown in the diagram and starts `htop` in the
> two right panes so you can watch processes on the Server and Client.
> If your SSH connection to the Server drops, the experiment continues in tmux.

Maximize your SSH terminal window and run the command once on the **Server**
before starting the experiments.

```bash
tmux new-session -s xmonitor -c ~/X-Monitor \; \
  split-window -h 'htop -s STARTTIME -H' \; \
  split-window -v 'ssh -t xmonitor-client htop -s STARTTIME -H' \; \
  run-shell 'sleep 2' \; \
  send-keys I \; select-pane -U \; send-keys I \; select-pane -L
```

```text
+---------------------------+---------------------------+
|                           | Server · htop             |
| Server · command shell    | Newest processes first    |
|                           +---------------------------+
| Run the AE scripts here   | Client · htop             |
|                           | Newest processes first    |
+---------------------------+---------------------------+
```

Run the commands in [Section 2.3](#23-reproducing-experimental-results)
in the **left pane**. For example, look for `memcached` on the Server
and `mutilate` on the Client.

<details>
<summary>Detach from or reattach to the tmux session</summary>

To leave the experiment running, press <kbd>Ctrl</kbd> + <kbd>b</kbd>,
release both keys, then press <kbd>d</kbd>.

After reconnecting to the **Server**, run this command to resume the session.

```bash
tmux attach -t xmonitor
```

</details>

#### ■ Experimental Results

On the **Server**, each claim has its own results directory (`data/claimN/`)
and plot directory (`figures/out/claimN/`), where `N` is the claim number.

Before rerunning an experiment, copy any CSVs and PDFs you want to keep,
as the scripts may overwrite them.

### 2.3 Reproducing Experimental Results

You can evaluate each claim independently.

#### 🔷 Claim 1: Traditional monitoring agents cannot achieve low-latency and low-interference monitoring.

Both experiments collect Memcached user metrics using Netdata's default
scheduling policy.

**Figure 4 · Monitoring latency**

<details>
<summary>Experiment steps and settings</summary>

1. The Server starts a four-thread Memcached instance, a microservice
   frontend with 2,000 backends, and Netdata on CPUs 0–1.
2. The Client generates microservice traffic and uses mutilate to load
   10,000 records into Memcached and issue reads.
3. Under this load, the Client requests Memcached metrics from Netdata
   at a target interval of 100 ms for about one minute. The script copies
   the per-request latency measurements to the Server.

</details>

```bash
# Run the measurement and plot Figure 4 on success.
python3 scripts/monitoring_latency.py --claim 1 && \
    ./figures/draw_monitoring_latency.sh --claim 1
```

Open `figures/out/claim1/fig4.pdf` and check the marker at the target
sampling interval of **100 ms**.

<details>
<summary>Download Figure 4 (PDF)</summary>

Run this command on your **local machine** while connected via Tailscale.

```bash
scp maruyama@frose.i.sslab.ics.keio.ac.jp:~/X-Monitor/figures/out/claim1/fig4.pdf .
```

</details>

> **Expected results** &nbsp; The marker should lie above zero. This means
> that some Netdata responses arrive after the next sample is due.

**Figure 5 · Monitoring interference**

<details>
<summary>Experiment steps and settings</summary>

1. The Server runs one four-thread Memcached instance on CPUs 0–1 without
   the microservice workload. It runs two configurations, first without
   monitoring and then with Netdata on the same CPUs.
2. For each configuration, the Client preloads 10,000 records. In the
   Netdata run, it also polls Memcached metrics every 100 ms.
3. The Client runs five 40-second read-only trials with 24 mutilate threads
   per configuration. The script records throughput and read latency for
   each trial.

</details>

```bash
# Run the measurement and plot Figure 5 on success.
python3 scripts/monitoring_interference.py --claim 1 && \
    ./figures/draw_monitoring_interference.sh --claim 1
```

Open `figures/out/claim1/fig5.pdf`. Compare the Netdata bar with the
**No Monitoring** baseline (dashed line) in each panel.

<details>
<summary>Download Figure 5 (PDF)</summary>

Run this command on your **local machine** while connected via Tailscale.

```bash
scp maruyama@frose.i.sslab.ics.keio.ac.jp:~/X-Monitor/figures/out/claim1/fig5.pdf .
```

</details>

> **Expected results** &nbsp; With Netdata, Memcached throughput should
> decrease (left) and 99th-percentile read latency should increase (right).
> This shows how frequent monitoring can slow down the monitored application.

#### 🔷 Claim 2: X-Monitor achieves low-latency monitoring at sub-second monitoring intervals.

Compare X-Monitor against three Netdata configurations (default, nice −19,
and FIFO priority 99). All use a 100 ms monitoring interval.

**Figures 8 and 9 · Monitoring latency**

<details>
<summary>Experiment steps and settings</summary>

1. For each configuration, the Server starts Memcached and a microservice
   frontend with 500, 1,000, or 2,000 backends on CPUs 0–1. It attaches
   X-Monitor to the monitoring interface or starts Netdata.
2. The Client generates microservice traffic and uses mutilate to issue
   Memcached reads. It requests either kernel or Memcached metrics at a
   target interval of 100 ms.
3. The script samples request latency for about one minute per configuration
   and copies the CSVs to the Server. The four monitoring configurations,
   two metric types, and three backend counts yield 24 runs.

</details>

```bash
# Run the measurement and plot Figures 8 and 9 on success.
python3 scripts/monitoring_latency.py --claim 2 && \
    ./figures/draw_monitoring_latency.sh --claim 2
```

Open `figures/out/claim2/monitoring-latency.pdf`. The top row shows kernel
metrics and the bottom row shows user metrics. From left to right, the
panels use 500, 1,000, and 2,000 backends.

<details>
<summary>Download Figures 8 and 9 (PDF)</summary>

Run this command on your **local machine** while connected via Tailscale.

```bash
scp maruyama@frose.i.sslab.ics.keio.ac.jp:~/X-Monitor/figures/out/claim2/monitoring-latency.pdf .
```

</details>

> **Expected results** &nbsp; X-Monitor's curve should stay near the left
> edge in both rows, even under the heaviest load (rightmost panels).
> Its monitoring latency should remain well below the sampling interval,
> while Netdata with default scheduling can exceed that interval.

#### 🔷 Claim 3: X-Monitor achieves low performance interference with the monitored application at sub-second monitoring intervals.

Measure Memcached performance with and without monitoring for both kernel
and user metrics. Compare X-Monitor at 100 ms with Netdata at 1,000 ms
(default) and 100 ms (default, nice, and FIFO).

**Figure 11 · Monitoring interference**

<details>
<summary>Experiment steps and settings</summary>

1. The Server starts a four-thread Memcached instance on CPUs 0–1 for each
   configuration, without the microservice workload. The Client preloads
   10,000 records.
2. The script tests 11 configurations. After one unmonitored baseline,
   the Server runs Netdata with four settings and attaches X-Monitor
   in a separate run for each metric type. The Client polls the active agent
   throughout each monitored trial.
3. The Client runs five 40-second read-only trials per configuration using
   24 mutilate threads. The script saves throughput and read latency in a
   timestamped directory. The plot uses the newest run.

</details>

```bash
# Run the measurement and plot Figure 11 on success.
python3 scripts/monitoring_interference.py --claim 3 && \
    ./figures/draw_monitoring_interference.sh --claim 3
```

Open `figures/out/claim3/fig11.pdf`. From left to right, the panels show
throughput, average read latency, and 99th-percentile read latency.
Compare each bar with the **No Monitoring** baseline (dashed line).

<details>
<summary>Download Figure 11 (PDF)</summary>

Run this command on your **local machine** while connected via Tailscale.

```bash
scp maruyama@frose.i.sslab.ics.keio.ac.jp:~/X-Monitor/figures/out/claim3/fig11.pdf .
```

</details>

> **Expected results** &nbsp; Compared with No Monitoring, X-Monitor causes
> little decrease in Memcached throughput and little increase in read latency.
> Netdata causes more noticeable performance degradation, particularly
> when collecting user metrics at a 100 ms interval.

## Troubleshooting

If a test or experiment exits unexpectedly, XDP attachment fails, a
monitoring request times out, or cleanup fails, wait for the test or
experiment to exit before running the following command on the **Server**.

```bash
python3 scripts/cleanup.py
```

This stops experiment processes on both machines, detaches XDP from the
monitoring port, removes stale Memcached registrations, and restores any
pending IRQ affinity changes from the current boot.

Wait for `Cleanup complete.` before restarting the basic test from Step 1
or rerunning the failed measurement. If recovery fails or the problem
persists, please contact the authors.
