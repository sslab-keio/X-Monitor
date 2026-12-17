#include <arpa/inet.h>
#include <netinet/in.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>

#define MAX_BACKEND 3000
#define CLIENT MAX_BACKEND
#define EPOLL_TIMEOUT_MS 7000
#define HEADER_SIZE 4
#define MAX_PAYLOAD_SIZE 60

static uint32_t get_wait_ms_for_backend(int idx, int total_backends) {
  int b1 = total_backends * 10 / 100; /* 10% */
  int b2 = total_backends * 50 / 100; /* 10% + 40% */
  int b3 = total_backends * 60 / 100; /* 50% + 10% */
  int b4 = total_backends * 70 / 100; /* 60% + 10% */
  /* remaining 30% goes to 5000 ms */

  if (idx < b1) {
    return 1;
  } else if (idx < b2) {
    return 100;
  } else if (idx < b3) {
    return 500;
  } else if (idx < b4) {
    return 1000;
  } else if (idx < total_backends) {
    return 5000;
  } else {
    fprintf(stderr, "invalid backend index: %d\n", idx);
    exit(EXIT_FAILURE);
  }
}

int main(int argc, char **argv) {
  if (argc < 3) {
    fprintf(stderr, "usage: %s <fanout> <output_file>\n", argv[0]);
    exit(EXIT_FAILURE);
  }

  int fanout = atoi(argv[1]);
  if (fanout < 1 || fanout > MAX_BACKEND) {
    fprintf(stderr, "fanout must be between 1 and %d\n", MAX_BACKEND);
    exit(EXIT_FAILURE);
  }

  const char *output_file = argv[2];
  FILE *fp = fopen(output_file, "w");
  if (fp == NULL) {
    perror("fopen");
    exit(EXIT_FAILURE);
  }

  int socks[MAX_BACKEND + 1];

  /*
   * backend 用 fanout 個 + client 用 1 個だけ作る
   * client 用ソケットは socks[CLIENT] を使う
   */
  for (int i = 0; i < fanout; i++) {
    socks[i] = socket(AF_INET, SOCK_DGRAM, 0);
    if (socks[i] < 0) {
      perror("socket");
      exit(EXIT_FAILURE);
    }

    struct sockaddr_in frontend_addr = {
        .sin_family = AF_INET,
        .sin_port = htons(53001 + i),
        .sin_addr.s_addr = htonl(INADDR_ANY),
    };

    socklen_t frontend_addrlen = sizeof(frontend_addr);

    if (bind(socks[i], (struct sockaddr *)&frontend_addr, frontend_addrlen) <
        0) {
      perror("bind");
      exit(EXIT_FAILURE);
    }
  }

  socks[CLIENT] = socket(AF_INET, SOCK_DGRAM, 0);
  if (socks[CLIENT] < 0) {
    perror("socket");
    exit(EXIT_FAILURE);
  }

  struct sockaddr_in client_listen_addr = {
      .sin_family = AF_INET,
      .sin_port = htons(53001 + CLIENT),
      .sin_addr.s_addr = htonl(INADDR_ANY),
  };

  socklen_t client_listen_addrlen = sizeof(client_listen_addr);

  if (bind(socks[CLIENT], (struct sockaddr *)&client_listen_addr,
           client_listen_addrlen) < 0) {
    perror("bind");
    exit(EXIT_FAILURE);
  }

  int epollfd = epoll_create1(0);
  if (epollfd < 0) {
    perror("epoll_create1");
    exit(EXIT_FAILURE);
  }

  for (int i = 0; i < fanout; i++) {
    struct epoll_event event = {
        .events = EPOLLIN,
        .data.fd = socks[i],
    };

    if (epoll_ctl(epollfd, EPOLL_CTL_ADD, socks[i], &event) < 0) {
      perror("epoll_ctl");
      exit(EXIT_FAILURE);
    }
  }

  struct timespec send_time, recv_time;

  while (1) {
    char client_buf[MAX_PAYLOAD_SIZE];
    char backend_buf[HEADER_SIZE + MAX_PAYLOAD_SIZE];
    struct sockaddr_in client_addr;
    socklen_t client_addrlen = sizeof(client_addr);

    ssize_t len = recvfrom(socks[CLIENT], client_buf, sizeof(client_buf), 0,
                           (struct sockaddr *)&client_addr, &client_addrlen);
    if (len < 0) {
      perror("recvfrom");
      exit(EXIT_FAILURE);
    }

    if (len > MAX_PAYLOAD_SIZE) {
      fprintf(stderr, "payload too large: %zd\n", len);
      exit(EXIT_FAILURE);
    }

    clock_gettime(CLOCK_MONOTONIC, &recv_time);

    for (int i = 0; i < fanout; i++) {
      struct sockaddr_in backend_addr = {
          .sin_family = AF_INET,
          .sin_port = htons(42001 + i),
          .sin_addr.s_addr = htonl(INADDR_LOOPBACK),
      };

      socklen_t backend_addrlen = sizeof(backend_addr);

      uint32_t wait_ms = get_wait_ms_for_backend(i, fanout);
      uint32_t wait_ms_net = htonl(wait_ms);

      memcpy(backend_buf, &wait_ms_net, HEADER_SIZE);
      memcpy(backend_buf + HEADER_SIZE, client_buf, len);

      if (sendto(socks[i], backend_buf, HEADER_SIZE + len, 0,
                 (struct sockaddr *)&backend_addr, backend_addrlen) < 0) {
        perror("sendto");
        exit(EXIT_FAILURE);
      }
    }

    int outstanding = fanout;

    while (outstanding > 0) {
      struct epoll_event events[MAX_BACKEND];

      int nb_events = epoll_wait(epollfd, events, fanout, EPOLL_TIMEOUT_MS);

      if (nb_events < 0) {
        perror("epoll_wait");
        exit(EXIT_FAILURE);
      }

      if (nb_events == 0) {
        fprintf(stderr, "epoll_wait timeout: remaining=%d\n", outstanding);
        break;
      }

      for (int i = 0; i < nb_events; i++) {
        char recv_buf[HEADER_SIZE + MAX_PAYLOAD_SIZE];
        if (recvfrom(events[i].data.fd, recv_buf, sizeof(recv_buf), 0, NULL,
                     NULL) < 0) {
          perror("recvfrom");
          exit(EXIT_FAILURE);
        }
      }

      outstanding -= nb_events;
    }

    clock_gettime(CLOCK_MONOTONIC, &send_time);

    long elapsed_time = (send_time.tv_sec - recv_time.tv_sec) * 1000L +
                        (send_time.tv_nsec - recv_time.tv_nsec) / 1000000L;

    fprintf(fp, "elapsed time from recv, fanout and shrink to send: %ld ms\n",
            elapsed_time);
    fflush(fp);
    printf("elapsed time from recv, fanout and shrink to send: %ld ms\n",
           elapsed_time);

    if (sendto(socks[CLIENT], client_buf, len, 0,
               (struct sockaddr *)&client_addr, client_addrlen) < 0) {
      perror("sendto");
      exit(EXIT_FAILURE);
    }
  }

  return EXIT_SUCCESS;
}
