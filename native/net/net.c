/* A small engine for neural networks: a list of steps over one block of memory. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "net.h"
#include <windows.h>

enum { O_END, O_COPY, O_ADD, O_SUB, O_MUL, O_DIV, O_POW, O_ACC, O_FILL, O_RELU, O_SIGMOID, O_TANH, O_SQRT, O_LOG, O_ERF, O_SQR, O_EXP, O_CLIP, O_DENSE, O_DEPTH, O_GRU, O_LSTM, O_DOT, O_MIX, O_NORM, O_SOFTMAX, O_TAKE, O_N };
typedef struct { char name[24]; int32_t at, dim[6], stride[6]; } Io;
struct Net {
    float *m, *pk, *zero, *tmp; /* everything, the matrices in the order dense() reads, a row of zeros, and room for a GRU */
    int32_t *prog, **step;
    float *cost;            /* work done after each step, as a share */
    Io *io;
    int steps, at, nio;
};

#ifdef NET_AVX2
#include <immintrin.h>
#define VL 8
#define N(x) avx2_##x
#include "run.h"
void net_step_avx2(Net *n, const int32_t *p) { avx2_step(n, p); }
#else
#define VL 4
#define N(x) sse_##x
#include "run.h"
void net_step_avx2(Net *n, const int32_t *p);

int net_simd(void) {
    static int have = -1;
    if (have < 0) { __builtin_cpu_init(); have = __builtin_cpu_supports("avx2") && __builtin_cpu_supports("fma"); }
    return have;
}
static float half(uint16_t h) {
    uint32_t s = (uint32_t)(h & 0x8000) << 16, e = h >> 10 & 31, f = h & 1023, r;
    if (e == 0) { float v = (float)f * 5.9604644775390625e-8f; return s ? -v : v; }
    r = s | (e == 31 ? 0x7f800000 : (e + 112) << 23) | f << 13;
    float v; memcpy(&v, &r, 4); return v;
}
static int up16(int n) { return (n + 15) & ~15; }
static float weigh(const int32_t *p) { /* about how long a step takes */
    switch (p[0]) {
    case O_DENSE: return 30 + (float)p[6] * p[7] * up16(p[8]) / 14;
    case O_GRU: return (float)p[10] * (120 + (p[11] + p[12]) * 3.f * p[12] / 14 + p[12] * 6);
    case O_LSTM: return (float)p[10] * (120 + (p[11] + p[12]) * 4.f * p[12] / 14 + p[12] * 8);
    case O_DOT: case O_MIX: return 20 + (float)p[5] * p[6] * p[7] / 7;
    case O_DEPTH: return 20 + (float)p[6] * p[7] * p[9] * p[10] / 8;
    case O_COPY: case O_ACC: { float n = 1; for (int i = 0; i < p[4]; i++) n *= p[5 + 4 * i]; return 20 + n; }
    case O_ADD: case O_SUB: case O_MUL: case O_DIV: { float n = 1; for (int i = 0; i < p[5]; i++) n *= p[6 + 4 * i]; return 20 + n / 3; }
    case O_NORM: return 20 + (float)p[6] * p[7] * 2;
    case O_SOFTMAX: return 20 + (float)p[4] * p[5];
    case O_ERF: return 20 + p[4] * 8.f;
    default: return 20 + (float)(p[0] == O_FILL ? p[3] : p[4]);
    }
}
/* the matrix (in, out) at m[at] in columns of 16 outputs */
static int pack(Net *n, int *used, int *seen, int *where, int *count, int at, int in, int out) {
    for (int i = 0; i < *count; i++) if (seen[i * 2] == at && seen[i * 2 + 1] == out) return where[i];
    int pos = *used;
    float *d = n->pk + pos;
    for (int o = 0; o < out; o += 16) for (int i = 0; i < in; i++) for (int k = 0; k < 16; k++) *d++ = o + k < out ? n->m[at + i * out + o + k] : 0;
    *used += in * up16(out);
    seen[*count * 2] = at; seen[*count * 2 + 1] = out; where[(*count)++] = pos;
    return pos;
}
/* whole pages, so what is not needed any more can go back to Windows */
static void *grab(size_t n) { return VirtualAlloc(NULL, n, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE); }
static void drop(void *p) { if (p) VirtualFree(p, 0, MEM_RELEASE); }
static void give(void *p, size_t n) {
    uintptr_t a = ((uintptr_t)p + 4095) & ~(uintptr_t)4095, b = ((uintptr_t)p + n) & ~(uintptr_t)4095;
    if (b > a) VirtualFree((void *)a, b - a, MEM_DECOMMIT);
}
/* large matrices of whole numbers are kept in 8 bits */
static int whole(const float *w, int n) {
    if (n < 8192) return 0;
    for (int i = 0; i < n; i++) if (w[i] != (float)(int)w[i] || w[i] > 127 || w[i] < -127) return 0;
    return 1;
}
static int narrow(float *w, int at, int n) { signed char *d = (signed char *)w; for (int i = 0; i < n; i++) d[i] = (signed char)w[i]; give(d + n, (size_t)n * 3); return at; }
void net_close(Net *n) {
    if (!n) return;
    drop(n->m); drop(n->pk); _aligned_free(n->tmp); free(n->prog); free(n->step); free(n->cost); free(n->io); free(n);
}
Net *net_open(const wchar_t *path) {
    FILE *f = _wfopen(path, L"rb");
    int32_t h[8], *seen = NULL, *where = NULL; char *raw = NULL; long len;
    if (!f) return NULL;
    Net *n = calloc(1, sizeof *n);
    if (!n || fread(h, 4, 8, f) != 8 || memcmp(h, "OSPN", 4) || h[1] != 2 || h[2] < 2 || h[3] < h[4] || h[3] > 200000000 || h[4] < 0 || h[7] < 1 || h[7] > 200 || h[6] < 0 || h[6] > h[4]) goto bad;
    n->nio = h[7]; n->io = malloc(sizeof(Io) * n->nio);
    n->m = grab(((size_t)h[3] + 64) * 4);
    if (!n->io || !n->m || fread(n->io, sizeof(Io), n->nio, f) != (size_t)n->nio) goto bad;
    int at = 0;
    for (int i = 0; i < h[5]; i++) {
        int32_t k[2];
        if (fread(k, 4, 2, f) != 2 || k[1] < 0 || k[1] > h[4] - at || k[0] < 0 || k[0] > 2) goto bad;
        len = k[1] * (k[0] == 0 ? 4L : k[0] == 1 ? 2L : 1L); len = (len + 3) & ~3L;
        if (!(raw = malloc(len + 4)) || fread(raw, 1, len, f) != (size_t)len) goto bad;
        if (k[0] == 0) memcpy(n->m + at, raw, (size_t)k[1] * 4);
        else if (k[0] == 1) for (int j = 0; j < k[1]; j++) n->m[at + j] = half(((uint16_t *)raw)[j]);
        else for (int j = 0; j < k[1]; j++) n->m[at + j] = ((signed char *)raw)[j];
        at += k[1]; free(raw); raw = NULL;
    }
    n->prog = malloc((size_t)h[2] * 4);
    if (at != h[4] || !n->prog || fread(n->prog, 4, h[2], f) != (size_t)h[2]) goto bad;
    int cnt = 0, room = 4096, most = 64;
    for (int i = 0; i < h[2] && n->prog[i]; i += n->prog[i + 1]) {
        const int32_t *p = n->prog + i;
        if (p[0] < 0 || p[0] >= O_N || p[1] < 2 || i + p[1] > h[2]) goto bad;
        cnt++;
        if (p[0] == O_DENSE) room += p[7] * up16(p[8]) + up16(p[8]);
        if ((p[0] == O_GRU || p[0] == O_LSTM) && p[10] * 4 * p[12] > most) most = p[10] * 4 * p[12];
        if ((p[0] == O_GRU || p[0] == O_LSTM) && p[12] > 512) goto bad;
        if (p[0] == O_GRU) room += (p[11] + p[12] + 2) * up16(3 * p[12]);
        if (p[0] == O_LSTM) room += (p[11] + p[12] + 1) * up16(4 * p[12]);
    }
    n->pk = grab((size_t)room * 4); n->tmp = _aligned_malloc((size_t)most * 4, 64); n->step = malloc(sizeof(void *) * (cnt + 1)); n->cost = malloc(4 * (cnt + 1));
    seen = malloc(sizeof(int) * 2 * (cnt * 4 + 1)); where = malloc(sizeof(int) * (cnt * 4 + 1));
    if (!n->pk || !n->tmp || !n->step || !n->cost || !seen || !where) goto bad;
    n->zero = n->pk;
    int used = 2048, have = 0; float sum = 0;
#define PK(k, in, out) p[k] = pack(n, &used, seen, where, &have, p[k], in, out)
    for (int i = 0; n->prog[i]; i += n->prog[i + 1]) {
        int32_t *p = n->prog + i;
        if (p[0] == O_DENSE && p[8] < 4) { /* few outputs: each one is a plain row */
            for (int o = 0; o < p[8]; o++) for (int k = 0; k < p[7]; k++) n->pk[used + o * p[7] + k] = n->m[p[4] + k * p[8] + o];
            p[4] = used; used = up16(used + p[7] * p[8]);
        } else if (p[0] == O_DENSE) {
            PK(4, p[7], p[8]); PK(5, 1, p[8]);
            if (p[4] >= 0 && whole(n->pk + p[4], p[7] * up16(p[8]))) { /* the next step that uses it finds it like this */
                int was = p[4]; p[4] = ~narrow(n->pk + was, was, p[7] * up16(p[8]));
                for (int k = 0; k < have; k++) if (where[k] == was) where[k] = p[4];
            }
        }
        if (p[0] == O_GRU) { PK(5, p[11], 3 * p[12]); PK(6, p[12], 3 * p[12]); PK(7, 1, 3 * p[12]); PK(8, 1, 3 * p[12]); }
        if (p[0] == O_LSTM) { PK(5, p[11], 4 * p[12]); PK(6, p[12], 4 * p[12]); PK(7, 1, 4 * p[12]); }
        n->step[n->steps] = p; n->cost[n->steps++] = sum += weigh(p);
    }
    for (int i = 0; i < n->steps; i++) n->cost[i] /= sum;
    give(n->m, (size_t)h[6] * 4);
    free(seen); free(where); fclose(f);
    return n;
bad:
    free(raw); free(seen); free(where); fclose(f); net_close(n);
    return NULL;
}
float *net_io(Net *n, const char *name, int *size, int *stride) {
    for (int i = 0; i < n->nio; i++) if (!strncmp(n->io[i].name, name, 24)) {
        int s = 1; for (int k = 0; k < 6; k++) s *= n->io[i].dim[k];
        if (size) *size = s;
        if (stride) memcpy(stride, n->io[i].stride, 24);
        return n->m + n->io[i].at;
    }
    return NULL;
}
void net_run(Net *n, float upto) {
    int fast = net_simd();
    while (n->at < n->steps && (upto >= 1 || (n->at ? n->cost[n->at - 1] : 0) < upto)) {
        if (fast) net_step_avx2(n, n->step[n->at]); else sse_step(n, n->step[n->at]);
        n->at++;
    }
    if (upto >= 1) n->at = 0;
}
#endif
