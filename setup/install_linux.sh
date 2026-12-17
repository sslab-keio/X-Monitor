#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

LINUX_DIR="$ROOT_DIR/vanilla/linux"
BUILD_DIR="$ROOT_DIR/build/linux"

# Reuse the running Server's root filesystem and CPU settings by default.
# AE Server: intel_idle.max_cstate=0 processor.max_cstate=0 intel_pstate=disable
cmdline=(--reuse-cmdline)
if [[ -v XMONITOR_CMDLINE ]]; then
  : "${XMONITOR_CMDLINE:?Unset XMONITOR_CMDLINE to reuse the running kernel command line}"
  cmdline=("--command-line=$XMONITOR_CMDLINE")
fi

KERNEL_VERSION=$(<"$BUILD_DIR/include/config/kernel.release")
: "${KERNEL_VERSION:?Missing kernel release. Run setup/build_linux.sh first}"

echo "[INFO] Installing Linux modules..."
sudo make -j"$(nproc)" -C "$LINUX_DIR" O="$BUILD_DIR" modules_install \
  2>"$BUILD_DIR/error_modules.log"

echo "[INFO] Installing Linux kernel..."
sudo make -j"$(nproc)" -C "$LINUX_DIR" O="$BUILD_DIR" install \
  2>"$BUILD_DIR/error_install.log"

echo "[INFO] Loading kernel with kexec..."
sudo kexec --load "/boot/vmlinuz-$KERNEL_VERSION" \
  --initrd="/boot/initrd.img-$KERNEL_VERSION" \
  "${cmdline[@]}"

echo "[INFO] Rebooting into the new kernel with kexec..."
sudo systemctl kexec
