#!/bin/sh

python3 ./generate_xmon_ids.py
sudo clang -O2 -g -Wall -target bpf -c xdp_user_indirectcopy.c -o xdp_user_indirectcopy.o
sudo ip link set enp23s0f0np0 xdpdrv off
sudo ip link set enp23s0f0np0 xdpdrv obj xdp_user_indirectcopy.o sec xdp.frags
