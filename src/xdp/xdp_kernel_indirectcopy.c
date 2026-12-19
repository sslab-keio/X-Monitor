#include <linux/bpf.h>
#include <bpf/bpf_endian.h>
#include <bpf/bpf_helpers.h>
#include "xmonitor_helpers.h"
#include <linux/if_ether.h>
#include <linux/ip.h>
#include <linux/snmp.h>
#include <linux/udp.h>
#include <netinet/in.h> // needed for "IPPROTO_UDP"

#define NUM_DISK_METRICS 32
#define MAX_VMSTAT_EVENTS 256
#define MAX_PRESSURE_CPUS 56
#define MAX_IPSTATS __IPSTATS_MIB_MAX
#define TCPUDP_MIB_MAX                                                    \
  (__UDP_MIB_MAX > __TCP_MIB_MAX ? __UDP_MIB_MAX : __TCP_MIB_MAX)

struct cpu_metrics {
  __u64 user;
  __u64 nice;
  __u64 system;
  __u64 idle;
  __u64 iowait;
  __u64 irq;
  __u64 softirq;
  __u64 steal;
  __u64 guest;
  __u64 guest_nice;
};

struct disk_metrics {
  int major;
  int minor;
  unsigned long stat_ios_read;
  unsigned long stat_merges_read;
  unsigned long stat_sectors_read;
  unsigned int stat_nsecs_read;
  unsigned long stat_ios_write;
  unsigned long stat_merges_write;
  unsigned long stat_sectors_write;
  unsigned int stat_nsecs_write;
  unsigned int stat_io_ticks;
  unsigned int stat_nsecs_total;
  unsigned long stat_ios_discard;
  unsigned long stat_merges_discard;
  unsigned long stat_sectors_discard;
  unsigned int stat_nsecs_discard;
  unsigned long stat_ios_stat_flush;
  unsigned int stat_nsecs_flush;
};

struct memory_metrics {
  unsigned long memtotal;
  unsigned long memfree;
  long memavailable;
  unsigned long buffers;
  long cached;
  unsigned long swapcached;
  unsigned long active;
  unsigned long inactive;
  unsigned long active_anon;
  unsigned long inactive_anon;
  unsigned long active_file;
  unsigned long inactive_file;
  unsigned long unevictable;
  unsigned long mlocked;
  unsigned long swaptotal;
  unsigned long swapfree;
  unsigned long dirty;
  unsigned long writeback;
  unsigned long anonpages;
  unsigned long mapped;
  unsigned long shmem;
  unsigned long kreclaimable;
  unsigned long slab;
  unsigned long sreclaimable;
  unsigned long sunreclaim;
  unsigned long kernelstack;
  unsigned long pagetables;
  unsigned long secpagetables;
  unsigned long nfs_unstable;
  unsigned long bounce;
  unsigned long writebacktmp;
  unsigned long commitlimit;
  unsigned long committed_as;
  unsigned long vmalloctotal;
  unsigned long vmallocused;
  unsigned long vmallocchunk;
  unsigned long percpu;
  long hardware_corrupted;
};

struct ip_metrics {
  __u64 values[MAX_IPSTATS];
};

struct tcp_udp_metrics {
  unsigned long tcp[TCPUDP_MIB_MAX];
  unsigned long udp[TCPUDP_MIB_MAX];
  unsigned long udplite[TCPUDP_MIB_MAX];
};

struct vmstat_metrics {
  __u32 nr_events;
  __u32 reserved;
  unsigned long event[MAX_VMSTAT_EVENTS];
};

struct pressure_metrics {
  __u32 cpu;
  __u32 some;
  __u32 full;
  __u32 reserved;
};

static __always_inline int append_vmstat_metrics(
    struct xdp_md *ctx, __u64 *payload_offset) {
  struct vmstat_metrics metrics;
  int size = xmon_get_vmstat_metrics_indirect_copy(
      (uint64_t)&metrics, sizeof(metrics));

  if (size < 0)
    return size;
  if (size < 8 || size > sizeof(metrics) ||
      (size - 8) % sizeof(unsigned long) != 0 ||
      metrics.nr_events > MAX_VMSTAT_EVENTS ||
      size != 8 + metrics.nr_events * sizeof(unsigned long))
    return -1;

  if (bpf_xdp_store_bytes(ctx, *payload_offset, &metrics, 8) < 0)
    return -1;
  *payload_offset += 8;

  for (int i = 0; i < MAX_VMSTAT_EVENTS; i++) {
    if (i >= metrics.nr_events)
      break;
    if (bpf_xdp_store_bytes(ctx, *payload_offset, &metrics.event[i],
                            sizeof(unsigned long)) < 0)
      return -1;
    *payload_offset += sizeof(unsigned long);
  }

  return size;
}

static __always_inline int append_pressure_metrics(
    struct xdp_md *ctx, __u64 *payload_offset, int pressure_type) {
  struct pressure_metrics metrics[MAX_PRESSURE_CPUS];
  int size;

  if (pressure_type == 0)
    size = xmon_get_pressure_io_indirect_copy(
        (uint64_t)&metrics, sizeof(metrics));
  else if (pressure_type == 1)
    size = xmon_get_pressure_cpu_indirect_copy(
        (uint64_t)&metrics, sizeof(metrics));
  else
    size = xmon_get_pressure_memory_indirect_copy(
        (uint64_t)&metrics, sizeof(metrics));

  if (size < 0)
    return size;
  if (size > sizeof(metrics) ||
      size % sizeof(struct pressure_metrics) != 0)
    return -1;

  for (int i = 0; i < MAX_PRESSURE_CPUS; i++) {
    if ((i + 1) * sizeof(struct pressure_metrics) > size)
      break;
    if (bpf_xdp_store_bytes(ctx, *payload_offset, &metrics[i],
                            sizeof(struct pressure_metrics)) < 0)
      return -1;
    *payload_offset += sizeof(struct pressure_metrics);
  }

  return size;
}

static __always_inline void swap_src_dst_mac(struct ethhdr *eth) {
    __u8 tmp[ETH_ALEN];
    __builtin_memcpy(tmp, eth->h_source, ETH_ALEN);
    __builtin_memcpy(eth->h_source, eth->h_dest, ETH_ALEN);
    __builtin_memcpy(eth->h_dest, tmp, ETH_ALEN);
}

static __always_inline void swap_src_dst_ip(struct iphdr *ip) {
    __be32 tmp = ip->saddr;
    ip->saddr = ip->daddr;
    ip->daddr = tmp;
}

static __always_inline void swap_src_dst_udp(struct udphdr *udp) {
    __be16 tmp = udp->source;
    udp->source = udp->dest;
    udp->dest = tmp;
}

SEC("xdp.frags")
int xdp_kernel_indirectcopy(struct xdp_md *ctx) {
    __u64 start, end, elapsed_cycles;
    bpf_rdtsc((long *)&start);
    void *data     = (void *)(unsigned long)ctx->data;
    void *data_end = (void *)(unsigned long)ctx->data_end;


    struct ethhdr eth;
    if (bpf_xdp_load_bytes(ctx, 0, &eth, sizeof(eth)) < 0) {
        return XDP_PASS;
    }

    if (eth.h_proto != bpf_htons(ETH_P_IP)) {
        return XDP_PASS;
    }

    __u64 offset = sizeof(struct ethhdr);

    struct iphdr ip;
    if (bpf_xdp_load_bytes(ctx, offset, &ip, sizeof(ip)) < 0) {
        return XDP_PASS;
    }

    __u64 ip_header_length = ip.ihl * 4;
    if (ip_header_length < sizeof(struct iphdr)) {
        return XDP_PASS;
    }

    if (ip.protocol != IPPROTO_UDP) {
        return XDP_PASS;
    }

    offset += ip_header_length;

    struct udphdr udp;
    if (bpf_xdp_load_bytes(ctx, offset, &udp, sizeof(udp)) < 0) {
        return XDP_PASS;
    }

    swap_src_dst_mac(&eth);
    swap_src_dst_ip(&ip);
    swap_src_dst_udp(&udp);
    udp.check = 0;

    // bpf_xdp_adjust_tail(ctx, 7000);

    bpf_xdp_store_bytes(ctx, 0, &eth, sizeof(struct ethhdr));
    bpf_xdp_store_bytes(ctx, sizeof(struct ethhdr), &ip, sizeof(struct iphdr));
    bpf_xdp_store_bytes(ctx, sizeof(struct ethhdr) + sizeof(struct iphdr), &udp, sizeof(struct udphdr));

    /* Header handling is completed. Write monitoring program below! */

    __u64 payload_offset = sizeof(struct ethhdr) + sizeof(struct iphdr) + sizeof(struct udphdr);

    struct cpu_metrics cpu_metrics;
    struct disk_metrics disk_metrics[NUM_DISK_METRICS];
    struct memory_metrics memory_metrics;
    struct ip_metrics ip_metrics;
    struct tcp_udp_metrics tcp_udp_metrics;

    int cpu_metrics_size;
    int disk_metrics_size;
    int memory_metrics_size;
    int ip_metrics_size;
    int tcp_udp_metrics_size;


    if ((cpu_metrics_size = bpf_get_cpu_metrics_indirect_copy(
        (uint64_t)&cpu_metrics, sizeof(struct cpu_metrics))) < 0) {
      bpf_printk("cpu fail: metrics size is %d\n", cpu_metrics_size);
      return XDP_ABORTED;
    }


    if ((disk_metrics_size = bpf_get_disk_metrics_indirect_copy(
        (uint64_t)&disk_metrics, sizeof(disk_metrics))) < 0) {
      bpf_printk("disk metrics fail: metrics size is %d\n", disk_metrics_size);
      return XDP_ABORTED;
    }


    if ((memory_metrics_size = bpf_get_memory_metrics_indirect_copy(
        (uint64_t)&memory_metrics, sizeof(struct memory_metrics))) < 0) {
      bpf_printk("memory metrics fail: metrics size is %d\n", memory_metrics_size);
      return XDP_ABORTED;
    }
  

    if ((ip_metrics_size = bpf_get_ipv4_metrics_indirect_copy(
        (uint64_t)&ip_metrics, sizeof(struct ip_metrics))) < 0) {
      bpf_printk("ipv4 metrics fail: metrics size is %d\n", ip_metrics_size);
      return XDP_ABORTED;
    }


    if ((tcp_udp_metrics_size = bpf_get_ipv4_tcp_udp_metrics_indirect_copy(
        (uint64_t)&tcp_udp_metrics, sizeof(struct tcp_udp_metrics))) < 0) {
      bpf_printk("ipv4 metrics fail: metrics size is %d\n", tcp_udp_metrics_size);
      return XDP_ABORTED;
    }


    if (cpu_metrics_size != sizeof(struct cpu_metrics)) return XDP_ABORTED;
    bpf_xdp_store_bytes(ctx, payload_offset, &cpu_metrics,
                        sizeof(struct cpu_metrics));
    payload_offset += sizeof(struct cpu_metrics);


    if (disk_metrics_size > sizeof(disk_metrics) ||
        disk_metrics_size % sizeof(struct disk_metrics) != 0)
      return XDP_ABORTED;
    //
    bpf_printk("kernel indirect start9");


// #pragma unroll
    for (int i = 0; i < NUM_DISK_METRICS; i++) {
      if ((i + 1) * sizeof(struct disk_metrics) > disk_metrics_size)
        break;
    //
      bpf_xdp_store_bytes(ctx, payload_offset, &disk_metrics[i],
                          sizeof(struct disk_metrics));
      payload_offset += sizeof(struct disk_metrics);
    }

    if (memory_metrics_size != sizeof(struct memory_metrics))
      return XDP_ABORTED;
    bpf_xdp_store_bytes(ctx, payload_offset, &memory_metrics,
                        sizeof(struct memory_metrics));
    payload_offset += sizeof(struct memory_metrics);

    if (ip_metrics_size != sizeof(struct ip_metrics)) return XDP_ABORTED;
    bpf_xdp_store_bytes(ctx, payload_offset, &ip_metrics,
                        sizeof(struct ip_metrics));
    payload_offset += sizeof(struct ip_metrics);

    if (tcp_udp_metrics_size != sizeof(struct tcp_udp_metrics))
      return XDP_ABORTED;
    bpf_xdp_store_bytes(ctx, payload_offset, &tcp_udp_metrics,
                        sizeof(struct tcp_udp_metrics));
    payload_offset += sizeof(struct tcp_udp_metrics);

    int metrics_size = append_vmstat_metrics(ctx, &payload_offset);
    if (metrics_size < 0) {
      bpf_printk("vmstat fail: metrics size is %d\n", metrics_size);
      return XDP_ABORTED;
    }

    metrics_size = append_pressure_metrics(ctx, &payload_offset, 0);
    if (metrics_size < 0) {
      bpf_printk("pressure io skipped: metrics size is %d\n", metrics_size);
    }

    metrics_size = append_pressure_metrics(ctx, &payload_offset, 1);
    if (metrics_size < 0) {
      bpf_printk("pressure cpu skipped: metrics size is %d\n", metrics_size);
    }

    metrics_size = append_pressure_metrics(ctx, &payload_offset, 2);
    if (metrics_size < 0) {
      bpf_printk("pressure memory skipped: metrics size is %d\n", metrics_size);
    }

    bpf_rdtsc((long *)&end);
    elapsed_cycles = end - start;
    bpf_printk("Elapsed cycles are %ld", elapsed_cycles);

    return XDP_TX;
}

char _license[] SEC("license") = "GPL";
