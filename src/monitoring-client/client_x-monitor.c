#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define DEST_ADDR "10.0.0.1" // Server
#define DEST_PORT 22222
#define RECV_ADDR "10.0.0.200" // Client
#define RECV_PORT 22222
#define NUMMONITORING_BASELINE 60
#define BUFFER_SIZE 7000

static void die_perror(const char *msg) {
  perror(msg);
  exit(1);
}

struct sample {
  struct timespec wall, sent;
  long elapsed_us;
  size_t bytes;
  struct timespec send_wall, kernel_recv;
};

int main(int argc, char **argv) {
  struct sockaddr_in send_addr, recv_addr;
  int sd;

  if (argc != 2) {
    printf("usage: ./manager result_filename|--continuous\n");
    return 0;
  }

  float interval;
  printf("Enter interval (unit is second): ");
  if (scanf("%f", &interval) != 1 || !(interval >= 0.000001f && interval <= NUMMONITORING_BASELINE)) {
    fprintf(stderr, "invalid monitoring interval\n");
    return 1;
  }
  const long count = (long)(NUMMONITORING_BASELINE / interval);
  const long target_us = (long)(interval * 1000000L);

  memset(&send_addr, 0, sizeof(send_addr));
  send_addr.sin_family = AF_INET;
  inet_aton(DEST_ADDR, &send_addr.sin_addr);
  send_addr.sin_port = htons(DEST_PORT);

  memset(&recv_addr, 0, sizeof(recv_addr));
  recv_addr.sin_family = AF_INET;
  inet_aton(RECV_ADDR, &recv_addr.sin_addr);
  recv_addr.sin_port = htons(RECV_PORT);

  if ((sd = socket(AF_INET, SOCK_DGRAM, 0)) < 0) {
    die_perror("socket recv");
  }

  if (bind(sd, (struct sockaddr *)&recv_addr, sizeof(recv_addr)) < 0) {
    die_perror("bind");
  }

  if (connect(sd, (struct sockaddr *)&send_addr, sizeof(send_addr)) < 0) {
    die_perror("connect");
  }

  /* Optional receive timestamps distinguish socket delivery from wakeup delay. */
  int diagnostics = getenv("FIG10_DIAGNOSTICS") != NULL;
  if (diagnostics) {
    int enabled = 1;
    if (setsockopt(sd, SOL_SOCKET, SO_TIMESTAMPNS, &enabled, sizeof(enabled)) < 0)
      die_perror("setsockopt(SO_TIMESTAMPNS)");
  }

  int continuous = strcmp(argv[1], "--continuous") == 0;
  FILE *fp = fopen(continuous ? "/dev/null" : argv[1], "w");
  if (!fp)
    die_perror("fopen");

  static const unsigned char request[BUFFER_SIZE];
  unsigned char metrics[BUFFER_SIZE];

  /* Warm-up: 1回だけ送受信して経路を安定化 */
  if (send(sd, request, sizeof(request), 0) < 0) {
    die_perror("send(warmup)");
  }
  ssize_t warmup_n = recv(sd, metrics, sizeof(metrics), 0);
  if (warmup_n < 0) {
    die_perror("recv(warmup)");
  }

  // Keep only timing data and byte counts. Format the CSV after the last poll.
  struct sample *samples = continuous ? NULL : calloc(count, sizeof(*samples));
  if (!continuous && !samples)
    die_perror("calloc");

  sleep(1);

  for (long i = 0; continuous || i < count; ++i) {
    struct timespec send_time, recv_time;
    struct timespec send_wall = {0}, recv_wall = {0}, kernel_recv = {0};
    if (diagnostics)
      clock_gettime(CLOCK_REALTIME, &send_wall);
    clock_gettime(CLOCK_MONOTONIC, &send_time);

    if (send(sd, request, sizeof(request), 0) < 0) {
      die_perror("send");
    }

    ssize_t nrecv;
    if (diagnostics) {
      struct iovec iov = {.iov_base = metrics, .iov_len = sizeof(metrics)};
      union {
        struct cmsghdr align;
        char bytes[CMSG_SPACE(sizeof(struct timespec))];
      } control;
      struct msghdr msg = {0};
      msg.msg_iov = &iov;
      msg.msg_iovlen = 1;
      msg.msg_control = control.bytes;
      msg.msg_controllen = sizeof(control.bytes);
      nrecv = recvmsg(sd, &msg, 0);
      clock_gettime(CLOCK_MONOTONIC, &recv_time);
      clock_gettime(CLOCK_REALTIME, &recv_wall);
      if (msg.msg_flags & MSG_CTRUNC) {
        fprintf(stderr, "receive timestamp was truncated\n");
        exit(1);
      }
      for (struct cmsghdr *cmsg = CMSG_FIRSTHDR(&msg); cmsg;
           cmsg = CMSG_NXTHDR(&msg, cmsg)) {
        if (cmsg->cmsg_level == SOL_SOCKET && cmsg->cmsg_type == SCM_TIMESTAMPNS &&
            cmsg->cmsg_len >= CMSG_LEN(sizeof(kernel_recv)))
          memcpy(&kernel_recv, CMSG_DATA(cmsg), sizeof(kernel_recv));
      }
      if (nrecv >= 0 && kernel_recv.tv_sec == 0) {
        fprintf(stderr, "missing kernel receive timestamp\n");
        exit(1);
      }
    } else {
      nrecv = recv(sd, metrics, BUFFER_SIZE, 0);
      clock_gettime(CLOCK_MONOTONIC, &recv_time);
    }
    if (nrecv < 0) {
      die_perror("recv");
    }

    long elapsed_us = (recv_time.tv_sec - send_time.tv_sec) * 1000000L +
                      (recv_time.tv_nsec - send_time.tv_nsec) / 1000L;

    if (!continuous) {
      struct sample *sample = &samples[i];
      sample->sent = send_time;
      sample->elapsed_us = elapsed_us;
      sample->bytes = nrecv;
      if (diagnostics) {
        sample->send_wall = send_wall;
        sample->kernel_recv = kernel_recv;
        sample->wall = recv_wall;
      } else {
        clock_gettime(CLOCK_REALTIME, &sample->wall);
      }
    }

    long remaining_us = target_us - elapsed_us;

    if (remaining_us > 0) {
      struct timespec req;
      req.tv_sec = remaining_us / 1000000L;
      req.tv_nsec = (remaining_us % 1000000L) * 1000L;
      nanosleep(&req, NULL);
    }

    if (continuous) {
      if (nrecv != BUFFER_SIZE) {
        fprintf(stderr, "unexpected X-Monitor response length\n");
        return 1;
      }
      printf("response %ld.%09ld\n", recv_time.tv_sec, recv_time.tv_nsec);
      fflush(stdout);
    }
  }

  for (long i = 0; i < count; ++i) {
    const struct sample *sample = &samples[i];
    char date[32];
    strftime(date, sizeof(date), "%Y/%m/%d-%H:%M:%S", localtime(&sample->wall.tv_sec));
    fprintf(fp, "%s.%06ld,%ld.%09ld,%ld,recv_bytes=%zu", date,
            sample->wall.tv_nsec / 1000, sample->sent.tv_sec, sample->sent.tv_nsec,
            sample->elapsed_us, sample->bytes);
    if (diagnostics) {
      fprintf(fp, ",send_wall_ns=%lld,kernel_recv_ns=%lld,recv_wall_ns=%lld",
              (long long)sample->send_wall.tv_sec * 1000000000LL + sample->send_wall.tv_nsec,
              (long long)sample->kernel_recv.tv_sec * 1000000000LL + sample->kernel_recv.tv_nsec,
              (long long)sample->wall.tv_sec * 1000000000LL + sample->wall.tv_nsec);
    }
    fputc('\n', fp);
  }
  free(samples);
  close(sd);
  if (ferror(fp) || fclose(fp) != 0)
    die_perror("write results");
  return 0;
}
