#include <stddef.h>
#include <stdint.h>

#ifndef bool
typedef _Bool bool;
#endif

#define EXTSTORE
#define SOCK_COOKIE_ID
#define SIZEOF_PTHREAD_MUTEX_T 40
#define MAX_NUMBER_OF_SLAB_CLASSES (63 + 1)
#define POWER_LARGEST 256 /* actual cap is 255 */
typedef unsigned int rel_time_t;
enum protocol {
  ascii_prot = 3, /* arbitrary value. */
  binary_prot,
  negotiating_prot, /* Discovering the protocol */
#ifdef PROXY
  proxy_prot,
#endif
};
typedef int __sig_atomic_t;
typedef __sig_atomic_t sig_atomic_t;

struct timeval_m {
  __time_t tv_sec;       /* Seconds.  */
  __suseconds_t tv_usec; /* Microseconds.  */
};


struct stats {
  uint64_t total_items;
  uint64_t total_conns;
  uint64_t rejected_conns;
  uint64_t malloc_fails;
  uint64_t listen_disabled_num;
  uint64_t slabs_moved;
  uint64_t slab_reassign_rescues;
  uint64_t slab_reassign_evictions_nomem;
  uint64_t slab_reassign_inline_reclaim;
  uint64_t slab_reassign_chunk_rescues;
  uint64_t slab_reassign_busy_items;
  uint64_t slab_reassign_busy_deletes;
  uint64_t lru_crawler_starts;
  uint64_t lru_maintainer_juggles;
  uint64_t time_in_listen_disabled_us;
  uint64_t log_worker_dropped;
  uint64_t log_worker_written;
  uint64_t log_watcher_skipped;
  uint64_t log_watcher_sent;
  uint64_t unexpected_napi_ids;
  uint64_t round_robin_fallback;
#ifdef TLS // collected only when TLS is defined. usually not defined.
  uint64_t ssl_proto_errors;
  uint64_t ssl_handshake_errors;
  uint64_t ssl_new_sessions;
#endif // only above is collected
};

// every metrics is collected
struct stats_state {
  uint64_t curr_items;
  uint64_t curr_bytes;
  uint64_t curr_conns;
  uint64_t hash_bytes;
  unsigned int conn_structs;
  unsigned int reserved_fds;
  unsigned int hash_power_level;
  unsigned int log_watchers;
  bool hash_is_expanding;
  bool accepting_conns;
  bool slab_reassign_running;
  bool lru_crawler_running;
};

struct settings {
  size_t maxbytes;
  int maxconns;
  int num_threads;
  bool maxconns_fast;
#ifdef TLS
  rel_time_t ssl_last_cert_refresh_time;
#endif
  // only above is collected
};

struct rusage {
  struct timeval_m ru_utime; // *
  struct timeval_m ru_stime; // *
};

#define THREAD_STATS_FIELDS\
  X(get_cmds)  \
  X(get_misses)\
  X(get_expired)\
  X(get_flushed)\
  X(touch_cmds)\
  X(touch_misses)\
  X(delete_misses)\
  X(incr_misses)\
  X(decr_misses)\
  X(cas_misses)\
  X(meta_cmds)\
  X(bytes_read)\
  X(bytes_written)\
  X(flush_cmds) \
  X(conn_yields) \
  X(auth_cmds) \
  X(auth_errors) \
  X(idle_kicks)\
  X(response_obj_oom)\
  X(response_obj_count)\
  X(response_obj_bytes)\
  X(read_buf_oom)\
  X(store_too_large)\
  X(store_no_memory)

/**
 * Stats stored per-thread.
 */
struct thread_stats {
#define X(name) uint64_t name;
  THREAD_STATS_FIELDS                   //*
  uint64_t read_buf_count;              //*
  uint64_t read_buf_bytes;              //*
  uint64_t read_buf_bytes_free;         //*
                                        // only above is collected
};

#define SLAB_STATS_FIELDS                                                      \
  X(set_cmds)                                                                  \
  X(get_hits)                                                                  \
  X(touch_hits)                                                                \
  X(delete_hits)                                                               \
  X(cas_hits)                                                                  \
  X(cas_badval)                                                                \
  X(incr_hits)                                                                 \
  X(decr_hits)

/** Stats stored per slab (and per thread). */
// every metrics is collected
struct slab_stats {
#define X(name) uint64_t name;
  SLAB_STATS_FIELDS
#undef X
};

typedef struct {
  uint64_t evicted;               // *
  uint64_t reclaimed;             // *
  uint64_t expired_unfetched;     // *
  uint64_t evicted_unfetched;     // *
  uint64_t evicted_active;        // *
  uint64_t crawler_reclaimed;     // *
  uint64_t crawler_items_checked; // *
  uint64_t lrutail_reflocked;     // *
  uint64_t moves_to_cold;         // *
  uint64_t moves_to_warm;         // *
  uint64_t moves_within_lru;      // *
  uint64_t direct_reclaims;       // *
  // only above is collected
} itemstats_t;
