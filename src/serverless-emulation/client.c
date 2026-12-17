#include <arpa/inet.h>
#include <inttypes.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/types.h>

#define N 1000000
#define MAX_BACKEND 3000
// #define MAX_BACKEND 500

static inline uint64_t rdtsc(void) {
  uint32_t lo, hi;

  /*
   * "mfence; lfence" looks redundant but this is not a mistake. Please
   * read Intel Software Developer Manual 2B 4.3 RDTSC for details.
   */
  asm volatile("mfence; lfence; rdtsc; lfence" : "=a"(lo), "=d"(hi)::"memory");

  return (uint64_t)hi << 32 | lo;
}

int main(int argc, char **argv) {
  int sock = socket(AF_INET, SOCK_DGRAM, 0);
  if (sock < 0) {
    perror("socket");
    exit(EXIT_FAILURE);
  }

  struct sockaddr_in client_addr = {
      .sin_family = AF_INET,
      .sin_port = htons(42009),
      .sin_addr.s_addr = htonl(INADDR_ANY),
  };

  socklen_t client_addrlen = sizeof(client_addr);

  if (bind(sock, (struct sockaddr *)&client_addr, client_addrlen) < 0) {
    perror("bind");
    exit(EXIT_FAILURE);
  }

  uint64_t *rtts = malloc(N * sizeof(*rtts));
  if (rtts == NULL) {
    perror("malloc");
    exit(EXIT_FAILURE);
  }

  struct sockaddr_in frontend_addr = {
      .sin_family = AF_INET,
      .sin_port = htons(53001 + MAX_BACKEND),
      .sin_addr.s_addr = htonl(0x0a0a0a01), /* 10.10.10.1 */
  };

  socklen_t frontend_addrlen = sizeof(frontend_addr);

  for (int i = 0; i < N; i++) {
    char buf[64] = "We the People of the United States";
    uint64_t tx = rdtsc();

    if (sendto(sock, buf, sizeof(buf), 0, (struct sockaddr *)&frontend_addr,
               frontend_addrlen) < 0) {
      perror("sendto");
      exit(EXIT_FAILURE);
    }

    if (recvfrom(sock, buf, sizeof(buf), 0, NULL, NULL) < 0) {
      perror("recvfrom");
      exit(EXIT_FAILURE);
    }

    uint64_t rx = rdtsc();
    rtts[i] = rx - tx;
  }

  for (int i = 0; i < N; i++) {
    printf("%" PRIu64 "\n", rtts[i]);
  }

  return EXIT_SUCCESS;
}
