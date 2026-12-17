#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

LINUX_DIR="$ROOT_DIR/vanilla/linux"
BUILD_DIR="$ROOT_DIR/build/linux"

mkdir -p "$BUILD_DIR"

echo "[INFO] Building Linux kernel..."
echo "[INFO] Source: $LINUX_DIR"
echo "[INFO] Build:  $BUILD_DIR"

cd "$LINUX_DIR"

make olddefconfig O="$BUILD_DIR"

./scripts/config --file "$BUILD_DIR/.config" --enable CONFIG_XMONITOR

make olddefconfig O="$BUILD_DIR"

make -j"$(nproc)" O="$BUILD_DIR" 2>"$BUILD_DIR/error.log"

echo "[INFO] Linux build completed."
echo "[INFO] Build artifacts are in $BUILD_DIR"
