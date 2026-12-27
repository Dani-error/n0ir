#pragma once
#include <sys/time.h>
#define FD_SETSIZE 1024
typedef struct {
    int fds_bits[FD_SETSIZE / 32];
} fd_set;
int select(int, fd_set *, fd_set *, fd_set *, struct timeval *);
