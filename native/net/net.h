/* Runs the neural networks of OSP (.net files, made by convert.py). No other library is needed. */
#ifndef OSP_NET_H
#define OSP_NET_H
#include <stdint.h>
typedef struct Net Net;
Net *net_open(const wchar_t *path);
void net_close(Net *n);
/* a buffer the network reads from or writes to. stride may be NULL. */
float *net_io(Net *n, const char *name, int *size, int *stride);
/* runs the steps up to this share (0..1] of all work, so one hop can be spread over several small pieces of time */
void net_run(Net *n, float upto);
int net_simd(void);
#endif
