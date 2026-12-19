#!/bin/bash

set -eux

PF0=enp181s0f0np0
PF1=enp181s0f1np1
VF0=enp181s0f0v0
VF1=enp181s0f0v1

sudo ip addr del 10.0.0.2/24 dev ${VF0} || true
sudo ip addr del 10.0.0.20/24 dev ${VF1} || true
sudo ip addr del 10.10.10.200/24 dev ${PF1} || true

sudo ip link set mtu 1500 dev ${PF0} || true
sudo ip link set mtu 1500 dev ${VF0} || true

echo 0 | sudo tee /sys/class/infiniband/mlx5_0/device/sriov_numvfs || true
