#!/usr/bin/env bash

NUM=$1
START_PORT=42001

for ((i = 0; i < NUM; i++)); do
  port=$((START_PORT + i))
  taskset -c 0,1 ./backend "$port" >/dev/null 2>&1 &
done
