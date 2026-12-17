#define _GNU_SOURCE
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define DEST_ADDR "10.0.0.1"
#define DEST_PORT 19999
#define RES_LEN 60000
#define NUMMONITORING_BASELINE 60

static char res[RES_LEN];

/* IMPORTANT: ensure server closes so recv() can reach EOF (0) */
const char *request_system =
    "GET /api/v1/allmetrics?format=shell&filter=system.* HTTP/1.1\r\n"
    "Host: " DEST_ADDR ":19999\r\n"
    "Connection: close\r\n"
    "\r\n";
const char *request_user =
    "GET /api/v1/allmetrics?format=shell&filter=memcached* HTTP/1.1\r\n"
    "Host: " DEST_ADDR ":19999\r\n"
    "Connection: close\r\n"
    "\r\n";

static void die_perror(const char *msg) {
  perror(msg);
  exit(1);
}

struct sample {
  struct timespec wall, sent;
  long elapsed_us;
  size_t bytes;
};

int main(int argc, char **argv) {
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

  int metrics;
  printf("Enter 0 or 1 which represent system metrics, user metrics "
         "respectively: ");
  if (scanf("%d", &metrics) != 1)
    return 1;

  const char *request;
  if (metrics == 0) {
    request = request_system;
  } else if (metrics == 1) {
    request = request_user;
  } else {
    puts("Error: specify 0 or 1");
    exit(1);
  }

  const char *chart = metrics ? "# chart: memcached" : "# chart: system.";
  const size_t chart_len = strlen(chart);
  struct sockaddr_in send_addr;
  memset(&send_addr, 0, sizeof(send_addr));
  send_addr.sin_family = AF_INET;
  inet_aton(DEST_ADDR, &send_addr.sin_addr);
  send_addr.sin_port = htons(DEST_PORT);

  int continuous = strcmp(argv[1], "--continuous") == 0;
  FILE *fp = fopen(continuous ? "/dev/null" : argv[1], "w");
  if (!fp)
    die_perror("fopen");

  /* Warm-up: one request to stabilize */
  {
    int sd = socket(AF_INET, SOCK_STREAM, 0);
    if (sd < 0)
      die_perror("socket");
    if (connect(sd, (struct sockaddr *)&send_addr, sizeof(send_addr)) < 0)
      die_perror("connect");
    if (send(sd, request, strlen(request), 0) < 0)
      die_perror("send");

    while (1) {
      ssize_t n = recv(sd, res, RES_LEN, 0);
      if (n < 0)
        die_perror("recv");
      if (n == 0)
        break;
    }
    close(sd);
  }

  // Keep only timing data and byte counts. Format the CSV after the last poll.
  struct sample *samples = continuous ? NULL : calloc(count, sizeof(*samples));
  if (!continuous && !samples)
    die_perror("calloc");

  sleep(1);

  for (long i = 0; continuous || i < count; ++i) {
    int sd = socket(AF_INET, SOCK_STREAM, 0);
    if (sd < 0)
      die_perror("socket");

    if (connect(sd, (struct sockaddr *)&send_addr, sizeof(send_addr)) < 0)
      die_perror("connect");

    if (send(sd, request, strlen(request), 0) < 0)
      die_perror("send");

    struct timespec send_time;
    clock_gettime(CLOCK_MONOTONIC, &send_time);

    struct timespec recv_time = send_time;
    size_t bytes = 0, overlap = 0;
    int found = 0;
    while (1) {
      ssize_t n = recv(sd, res + overlap, sizeof(res) - overlap, 0);
      if (n < 0)
        die_perror("recv");
      if (n == 0)
        break;
      clock_gettime(CLOCK_MONOTONIC, &recv_time);
      bytes += n;

      // Fig. 11 checks the chart even if its name spans two TCP reads.
      if (continuous && !found) {
        size_t len = overlap + n;
        found = memmem(res, len, chart, chart_len) != NULL;
        overlap = len < chart_len ? len : chart_len - 1;
        memmove(res, res + len - overlap, overlap);
      }
    }
    close(sd);

    long elapsed_time = (recv_time.tv_sec - send_time.tv_sec) * 1000000L +
                        (recv_time.tv_nsec - send_time.tv_nsec) / 1000L;

    if (continuous) {
      if (!found) {
        fprintf(stderr, "missing requested Netdata metrics\n");
        return 1;
      }
      printf("response %ld.%09ld\n", recv_time.tv_sec, recv_time.tv_nsec);
      fflush(stdout);
    } else {
      struct sample *sample = &samples[i];
      clock_gettime(CLOCK_REALTIME, &sample->wall);
      sample->sent = send_time;
      sample->elapsed_us = elapsed_time;
      sample->bytes = bytes;
    }

    long remaining_us = target_us - elapsed_time;
    if (remaining_us > 0) {
      struct timespec req;
      req.tv_sec = remaining_us / 1000000L;
      req.tv_nsec = (remaining_us % 1000000L) * 1000L;
      nanosleep(&req, NULL);
    }
  }

  for (long i = 0; i < count; ++i) {
    const struct sample *sample = &samples[i];
    char date[32];
    strftime(date, sizeof(date), "%Y/%m/%d-%H:%M:%S", localtime(&sample->wall.tv_sec));
    fprintf(fp, "%s.%06ld,%ld.%09ld,%ld,recv_bytes=%zu", date,
            sample->wall.tv_nsec / 1000, sample->sent.tv_sec, sample->sent.tv_nsec,
            sample->elapsed_us, sample->bytes);
    fputc('\n', fp);
  }
  free(samples);
  if (ferror(fp) || fclose(fp) != 0)
    die_perror("write results");
  return 0;
}
