#include <arpa/inet.h>
#include <inttypes.h>
#include <netinet/in.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define HEADER_SIZE 4
#define BUF_SIZE 64

static void busy_wait_ms(uint32_t wait_ms) {
  struct timespec start, now;
  uint64_t wait_ns = (uint64_t)wait_ms * 1000ULL * 1000ULL;

  if (clock_gettime(CLOCK_MONOTONIC, &start) < 0) {
    perror("clock_gettime");
    exit(EXIT_FAILURE);
  }

  while (1) {
    if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) {
      perror("clock_gettime");
      exit(EXIT_FAILURE);
    }

    uint64_t elapsed_ns =
        (uint64_t)(now.tv_sec - start.tv_sec) * 1000ULL * 1000ULL * 1000ULL +
        (uint64_t)(now.tv_nsec - start.tv_nsec);

    if (elapsed_ns >= wait_ns) {
      break;
    }
  }
}

int main(int argc, char **argv) {
  if (argc < 2) {
    fprintf(stderr, "argc < 2: Specify port number\n");
    exit(EXIT_FAILURE);
  }

  int sock = socket(AF_INET, SOCK_DGRAM, 0);
  if (sock < 0) {
    perror("socket");
    exit(EXIT_FAILURE);
  }

  struct sockaddr_in backend_addr = {
      .sin_family = AF_INET,
      .sin_port = htons(atoi(argv[1])),
      .sin_addr.s_addr = htonl(INADDR_ANY),
  };

  socklen_t backend_addrlen = sizeof(backend_addr);

  if (bind(sock, (struct sockaddr *)&backend_addr, backend_addrlen) < 0) {
    perror("bind");
    exit(EXIT_FAILURE);
  }

  while (1) {
    char buf[BUF_SIZE];
    struct sockaddr_in frontend_addr = {};
    socklen_t frontend_addrlen = sizeof(frontend_addr);

    ssize_t len =
        recvfrom(sock, buf, sizeof(buf), 0, (struct sockaddr *)&frontend_addr,
                 &frontend_addrlen);
    if (len < 0) {
      perror("recvfrom");
      exit(EXIT_FAILURE);
    }

    if (len < HEADER_SIZE) {
      fprintf(stderr, "received packet too short: %zd\n", len);
      continue;
    }

    uint32_t wait_ms_net;
    memcpy(&wait_ms_net, buf, HEADER_SIZE);
    uint32_t wait_ms = ntohl(wait_ms_net);

    busy_wait_ms(wait_ms);

    if (sendto(sock, buf, len, 0, (struct sockaddr *)&frontend_addr,
               frontend_addrlen) < 0) {
      perror("sendto");
      exit(EXIT_FAILURE);
    }
  }

  return EXIT_SUCCESS;
}
