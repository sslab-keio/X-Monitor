#include <linux/bpf.h>
#include <bpf/bpf_endian.h>
#include <bpf/bpf_helpers.h>
#include "xmonitor_helpers.h"
#include <linux/if_ether.h>
#include <linux/ip.h>
#include <linux/udp.h>
#include <netinet/in.h> // needed for "IPPROTO_UDP"
#include "memcached_metrics.h"
#include "xmon_ids.h"

#define NUM_APP 1

struct memcached_metrics {
  struct stats stats;
  struct stats_state stats_state;
  struct settings settings;
  struct rusage rusage;
  struct thread_stats thread_stats;
  struct slab_stats slab_stats;
  itemstats_t totals;
};

enum {
  STATS,
  STATS_STATE,
  SETTINGS,
  RUSAGE,
  THREAD_STATS,
  SLAB_STATS,
  TOTALS,
};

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
int xdp_user_indirectcopy_memcached(struct xdp_md *ctx) {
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

    struct memcached_metrics memcached_metrics[NUM_APP];
    
    for (int i = 0; i < NUM_APP; i++) {
      int metrics_size = 0;
      if ((metrics_size = bpf_user_met_indirect_copy((uint64_t)&memcached_metrics[i], sizeof(struct memcached_metrics), xmon_id_array[i])) < 0) {
        bpf_printk("[ABORTED] id: %d, total_metrics_size is %d \n", xmon_id_array[i], metrics_size);
        return XDP_ABORTED;
      }
    }
    
    for (int i = 0; i < NUM_APP; i++) {
      if ((void *)payload_offset + sizeof(struct memcached_metrics) > data_end) return XDP_PASS;
      bpf_xdp_store_bytes(ctx, payload_offset, &memcached_metrics[i], sizeof(struct memcached_metrics));
      payload_offset += sizeof(struct memcached_metrics);
    }

    bpf_rdtsc((long *)&end);
    elapsed_cycles = end - start;
    bpf_printk("Elapsed cycles are %ld", elapsed_cycles);

    return XDP_TX;
}

char _license[] SEC("license") = "GPL";
