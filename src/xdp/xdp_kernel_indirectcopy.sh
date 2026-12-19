#!/bin/sh

sudo clang -O2 -g -Wall -target bpf -c xdp_kernel_indirectcopy.c -o xdp_kernel_indirectcopy.o
sudo ip link set enp23s0f0np0 xdpdrv off
sudo ip link set enp23s0f0np0 xdpdrv obj xdp_kernel_indirectcopy.o sec xdp.frags
