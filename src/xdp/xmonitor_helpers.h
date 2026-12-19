#ifndef XMONITOR_HELPERS_H
#define XMONITOR_HELPERS_H

#include <linux/bpf.h>

// Helper IDs are fixed by include/uapi/linux/bpf.h in the patched kernel.
static void (*bpf_rdtsc)(long *) = (void *) 214;
static int (*bpf_user_met_indirect_copy)(__u64 buffer, __u32 buffer_size, __u32 port) = (void *) 216;
static int (*bpf_get_disk_metrics_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 222;
static int (*bpf_get_memory_metrics_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 223;
static int (*bpf_get_ipv4_metrics_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 224;
static int (*bpf_get_ipv4_tcp_udp_metrics_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 225;
static int (*bpf_get_cpu_metrics_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 226;
static int (*xmon_get_vmstat_metrics_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 227;
static int (*xmon_get_pressure_io_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 228;
static int (*xmon_get_pressure_cpu_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 229;
static int (*xmon_get_pressure_memory_indirect_copy)(__u64 buffer, __u32 buffer_size) = (void *) 230;

#endif /* XMONITOR_HELPERS_H */
