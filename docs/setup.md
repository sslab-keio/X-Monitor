# Manual Setup Guide

**AEC reviewers can skip this guide.** The provided machines are ready for the
[Basic Functionality Test](../README.md#11-basic-functionality-test-kick-the-tires).

Use this guide to prepare your own two dedicated x86-64 machines. See the
[reference environment](../README.md#experimental-environment) for the
hardware and software versions. The instructions assume Ubuntu 24.04, Bash,
Git, Python 3, and sudo access. The Server also needs Nix with `nix-shell`.
Use the same repository revision and absolute checkout path on both machines.
Run each command block from the repository root on the indicated machine.

## Before you start

The setup scripts change interface addresses and the monitoring MTU. Keep
management traffic on a separate interface. Check these settings before
running any commands that change the network or boot configuration.

| Setting | Where to check |
| --- | --- |
| Monitoring and application interfaces | [Server setup](../setup/setup_server.sh), [Client setup](../setup/setup_client.sh), and the shell scripts in [src/xdp/](../src/xdp/) |
| Application and monitoring addresses | [Getting Started](../scripts/getting_started.py), [monitoring clients](../src/monitoring-client/), [workload client](../src/serverless-emulation/client.c), and [experiment scripts](../scripts/) |
| Client SSH alias and checkout paths for full experiments | `remote_host` and `remote_*` in [monitoring_latency.py](../scripts/monitoring_latency.py) |
| CPU and NIC placement for full experiments | [experiment_irq.py](../scripts/experiment_irq.py) expects CPUs 0–55 online, mlx5 completion interrupts, and inactive irqbalance. The Client uses NUMA nodes 0 and 1. |
| Netdata account and Memcached address | After applying the patches, review `run as user`, `web files owner`, and the collector address under `vanilla/netdata/netdata-conf/`. |

Use two network ports per machine. The monitoring path must support a
9,000-byte MTU end to end and native XDP with multi-buffer support on the
Server. The workload path uses a 1,500-byte MTU.

## Server Side Setup

### ▪ Fetch the sources and apply the patches

Start with clean submodules. [apply_patches.sh](../setup/apply_patches.sh)
applies the Linux, Netdata, Memcached, and LLVM patches in that order.
Run it once. If it stops, check which patches already applied before retrying.

```bash
git submodule update --init --recursive --depth 1
./setup/apply_patches.sh
sudo apt-get install --no-upgrade --no-remove build-essential autotools-dev automake libevent-dev \
    cmake ninja-build libbpf-dev libc6-dev-i386 iproute2 numactl rsync python3-venv
```

### ▪ Build and boot the patched Linux kernel

[build_linux.sh](../setup/build_linux.sh) uses the toolchain in
[shell.nix](../shell.nix), enables `CONFIG_XMONITOR`, and writes build
artifacts to `build/linux/`. Start with a kernel configuration that supports
your boot device, networking hardware, and BPF. If the distribution config
references signing certificates, make sure those files are available in
the kernel source tree or adjust the paths for your installation.

```bash
mkdir -p build/linux
cp "/boot/config-$(uname -r)" build/linux/.config
nix-shell --run './setup/build_linux.sh'
grep '^CONFIG_XMONITOR=y$' build/linux/.config
```

The reference Server runs one hardware thread per core (56 logical CPUs).
Its CPU-related kernel parameters are

```text
intel_idle.max_cstate=0 processor.max_cstate=0 intel_pstate=disable
```

The Server exposes POLL and C1 through CPUIdle. C1 remains enabled.
Check the CPU topology and boot parameters on your Server with
`lscpu` and `cat /proc/cmdline`.

Choose **one** boot method on your own Server. Keep a working kernel
available for recovery.

**Normal reboot.** Install the modules and kernel from the build tree.

```bash
sudo make -C vanilla/linux O="$PWD/build/linux" modules_install
sudo make -C vanilla/linux O="$PWD/build/linux" install
```

Verify that the bootloader and initramfs are ready, then reboot and select
the newly installed kernel.

**Alternative: kexec.** We used kexec on the original testbed.
[install_linux.sh](../setup/install_linux.sh) requires kexec support and
`kexec-tools`. It installs the modules and kernel, loads the matching kernel
and initramfs from `/boot`, and **immediately reboots the Server**, disconnecting SSH.

By default, `kexec --reuse-cmdline` carries over the running Server's boot
parameters, including the root filesystem and CPU settings. Check
`/proc/cmdline` first. If your new kernel needs different parameters, set
`XMONITOR_CMDLINE` to the complete kernel command line before running the script.

```bash
./setup/install_linux.sh
```

After either method, log back in, verify that `uname -r` matches
`build/linux/include/config/kernel.release`, and configure the Server
interfaces. Reapply the network setup after a reboot if needed.

```bash
uname -r
grep '^CONFIG_XMONITOR=y$' "/boot/config-$(uname -r)"
./setup/setup_server.sh
```

### ▪ Build the serverless workload and Memcached

The patched Memcached needs `linux/xmon.h`. Copy the user-space header from
the patched kernel into a local include directory before configuring it.

```bash
gcc -o src/serverless-emulation/backend src/serverless-emulation/backend.c
gcc -o src/serverless-emulation/frontend src/serverless-emulation/frontend.c

mkdir -p build/include/linux
cp vanilla/linux/include/uapi/linux/xmon.h build/include/linux/
(
    cd vanilla/memcached
    ./autogen.sh
    CPPFLAGS="-I$PWD/../../build/include" ./configure
    make
)
```

### ▪ Build and install LLVM and Clang

The LLVM patch changes the BPF stack size limit. The XDP scripts compile
programs at launch with `sudo clang`. Check that this resolves to the patched
compiler after installation.

```bash
cmake -S vanilla/llvm/llvm -B vanilla/llvm/build -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DLLVM_ENABLE_PROJECTS="clang;lld"
cmake --build vanilla/llvm/build -j "$(nproc)"
sudo cmake --install vanilla/llvm/build
sudo clang --version
```

### ▪ Build and install Netdata

Use the dependency installer from the pinned Netdata checkout. The installer
may start a system service. Stop and disable it so the experiment scripts can
launch Netdata with their own configurations. The experiment account needs
permission to execute `go.d.plugin`.

```bash
(
    cd vanilla/netdata
    bash packaging/installer/install-required-packages.sh -i netdata
    sudo ./netdata-installer.sh
)
sudo systemctl stop netdata
sudo systemctl disable netdata
sudo chmod 755 /usr/libexec/netdata/plugins.d/go.d.plugin
```

## Client Side Setup

### ▪ Fetch mutilate and configure the network

```bash
git submodule update --init --depth 1 vanilla/mutilate
sudo apt-get install --no-upgrade --no-remove build-essential scons gengetopt libevent-dev \
    libzmq3-dev cppzmq-dev iproute2 numactl rsync
./setup/setup_client.sh
```

### ▪ Build the monitoring clients and workload generators

The `sed` command updates Python 2 print statements in mutilate's
`SConstruct` for Python 3.

```bash
gcc -o src/monitoring-client/client_netdata src/monitoring-client/client_netdata.c
gcc -o src/monitoring-client/client_x-monitor src/monitoring-client/client_x-monitor.c
gcc -o src/serverless-emulation/client src/serverless-emulation/client.c
(
    cd vanilla/mutilate
    sed -i -E 's/print "(.*)"/print("\1")/g' SConstruct
    scons
)
```

## Check the setup

Run the [Basic Functionality Test](../README.md#11-basic-functionality-test-kick-the-tires)
and [Cleanup](../README.md#12-cleanup). Before full experiments, verify that
the Server can reach the Client over SSH and that both dry runs recognize
the Server's IRQ configuration.

```bash
python3 scripts/monitoring_latency.py --dry-run
python3 scripts/monitoring_interference.py --dry-run
```
