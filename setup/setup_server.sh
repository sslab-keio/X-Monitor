#!/bin/bash

set -eux

PF0=enp23s0f0np0
PF1=enp23s0f1np1

sudo ip addr del 10.0.0.1/24 dev ${PF0} || true
sudo ip addr del 10.10.10.1/24 dev ${PF1} || true

sudo ip addr add 10.0.0.1/24 dev ${PF0}
sudo ip addr add 10.10.10.1/24 dev ${PF1}

sudo ip link set mtu 9000 dev ${PF0}

ip addr show ${PF0}
ip addr show ${PF1}
