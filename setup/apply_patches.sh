#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "[INFO] Applying Linux patch..."
git -C "$ROOT_DIR/vanilla/linux" apply \
  "$ROOT_DIR/patches/linux.patch"

echo "[INFO] Applying Netdata patch..."
git -C "$ROOT_DIR/vanilla/netdata" apply \
  "$ROOT_DIR/patches/netdata.patch"

echo "[INFO] Applying Memcached patch..."
git -C "$ROOT_DIR/vanilla/memcached" apply \
  "$ROOT_DIR/patches/memcached.patch"

echo "[INFO] Applying LLVM patch..."
git -C "$ROOT_DIR/vanilla/llvm" apply \
  "$ROOT_DIR/patches/llvm.patch"

echo "[INFO] Done."
