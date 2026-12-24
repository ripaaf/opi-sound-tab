#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "echo.h"
#include "kiss_fft.h"

#define N (2 * ECB)
#ifndef LOW
#define LOW 4
#define OVER 1.7f
#endif
#ifndef KA2
#define KA2 0.998f
#define KCON 1
#define KPSI 0.1f
#define KHALF 1.f
#define KQ 1.f
#endif
#ifndef REAL
#define REAL 0.45f
#endif
#define SLOTS 16 /* quarters of a second */
#define NB 24 /* bands in which the left-over echo is learned */
struct Echo {
    Ec X[ECH][ECF];         /* spectra of the speakers, newest at pos */
    Ec W[ECP][ECF];         /* the room */
    float C[ECP][ECF];      /* how unsure each part of W is */
    float xe[ECH][4];       /* loudness in 4 bands, to find the delay */
    float x[N], psi[ECF], win[N], eh[N], yh[N];
    float lo[NB][SLOTS], ce[NB], cy[NB], leak[NB], cur[NB], mn[NB][8], firm[NB], tail[ECF], pg[ECF];
    float me[4], cx[ECH], cc[ECH], ms;
    float er, near, gone, loud;
    int pos, t, d0, votes, want, quiet, worse, real;
    float mb, mm, bb, use;
};
static kiss_fft_state *K;
static int edge[NB + 1];

void ec_fft2(const float *a, const float *b, Ec *A, Ec *B) {
    kiss_fft_cpx i[N], o[N];
    for (int k = 0; k < N; k++) { i[k].r = a[k]; i[k].i = b ? b[k] : 0; }
    rnn_fft_c(K, i, o); /* scaled by 1/N */
    for (int k = 0; k <= ECB; k++) {
        kiss_fft_cpx p = o[k], q = o[(N - k) % N];
        A[k].re = 0.5f * N * (p.r + q.r); A[k].im = 0.5f * N * (p.i - q.i);
        if (B) { B[k].re = 0.5f * N * (p.i + q.i); B[k].im = 0.5f * N * (q.r - p.r); }
    }
}
void ec_ifft2(const Ec *A, const Ec *B, float *a, float *b) {
    static const Ec z;
    kiss_fft_cpx i[N], o[N];
    for (int k = 0; k <= ECB; k++) { /* inverse through the forward transform of the mirrored spectrum */
        Ec p = A[k], q = B ? B[k] : z;
        if (k == 0 || k == ECB) p.im = q.im = 0;
        i[(N - k) % N].r = p.re - q.im; i[(N - k) % N].i = p.im + q.re;
        if (k && k < ECB) { i[k].r = p.re + q.im; i[k].i = q.re - p.im; }
    }
    rnn_fft_c(K, i, o);
    for (int k = 0; k < N; k++) { a[k] = o[k].r; if (b) b[k] = o[k].i; }
}
void echo_reset(Echo *e) {
    float win[N];
    memcpy(win, e->win, sizeof win); memset(e, 0, sizeof *e); memcpy(e->win, win, sizeof win);
    for (int p = 0; p < ECP; p++) for (int k = 0; k < ECF; k++) e->C[p][k] = 1;
    for (int k = 0; k < ECF; k++) { e->psi[k] = 1e-3f; e->pg[k] = 1; }
    for (int b = 0; b < NB; b++) { e->leak[b] = e->firm[b] = 0.5f; e->cur[b] = 1e9f; for (int i = 0; i < 8; i++) e->mn[b][i] = 0.5f; for (int i = 0; i < SLOTS; i++) e->lo[b][i] = 0.5f; }
    e->near = 1;
}
Echo *echo_new(void) {
    Echo *e = calloc(1, sizeof *e);
    if (!e) return NULL;
    if (!K) {
        K = rnn_fft_alloc(N, NULL, NULL, 0);
        for (int b = 0; b <= NB; b++) edge[b] = (int)(ECF * (pow(1 + 24000. / 700, b / (double)NB) - 1) * 700 / 24000 + 0.5);
        for (int b = 1; b <= NB; b++) if (edge[b] < edge[b - 1] + 2) edge[b] = edge[b - 1] + 2;
        edge[NB] = ECF;
    }
    for (int i = 0; i < N; i++) { double s = sin(M_PI / 2 * (i + 0.5) / ECB); e->win[i] = (float)sin(M_PI / 2 * s * s); }
    echo_reset(e);
    return e;
}
void echo_free(Echo *e) { free(e); }
float echo_near(const Echo *e) { return e->near; }
float echo_gone(const Echo *e) { return e->gone; }
int echo_playing(const Echo *e) { return e->loud > 1e-6f && e->real > 0; }
int echo_delay(const Echo *e) { return e->d0; }

/* Slow speakers: compare how the loudness of both moves, for every delay up to 0.8 s */
static void find_delay(Echo *e, const Ec *M, const Ec *X) {
    static const int f[5] = {6, 20, 50, 100, 200};
    float *x = e->xe[e->pos], m[4];
    for (int b = 0; b < 4; b++) {
        float s = 1e-3f, r = 1e-3f;
        for (int k = f[b]; k < f[b + 1]; k++) { s += X[k].re * X[k].re + X[k].im * X[k].im; r += M[k].re * M[k].re + M[k].im * M[k].im; }
        x[b] = log10f(s); m[b] = log10f(r);
    }
    if (e->loud < 1e-7f) return;
    for (int b = 0; b < 4; b++) { float d = m[b] - e->me[b]; e->me[b] += 0.02f * d; m[b] = d; e->ms += 0.004f * (d * d - e->ms); }
    static float xm[4]; /* both around their slow average */
    float best = 0, here = 0; int at = 0; /* here: how well the delay that is used now fits */
    for (int b = 0; b < 4; b++) xm[b] += 0.02f * (x[b] - xm[b]);
    for (int l = 0; l < ECH - 2; l++) {
        const float *y = e->xe[(e->pos + ECH - l) % ECH]; float s = 0, q = 0;
        for (int b = 0; b < 4; b++) { float d = y[b] - xm[b]; s += d * m[b]; q += d * d; }
        e->cx[l] += 0.004f * (s - e->cx[l]); e->cc[l] += 0.004f * (q - e->cc[l]);
        float r = e->cx[l] / sqrtf(e->cc[l] * e->ms * 4 + 1e-6f);
        if (r > best) { best = r; at = l; }
        if (l >= e->d0 && l < e->d0 + ECP / 2 && r > here) here = r;
    }
    int want = at > 3 ? at - 3 : 0;
    if (best > 0.45f && best > here + 0.12f && e->er < 4 && (want > e->d0 + ECP / 2 || want + 1 < e->d0)) { if (abs(want - e->want) > 2) e->votes = 0; e->want = want; e->votes++; } else e->votes = 0;
    if (e->votes > 150) { /* a while of the same answer: move the filter there */
        int by = want - e->d0;
        static Ec w[ECP][ECF];
        memcpy(w, e->W, sizeof w);
        for (int p = 0; p < ECP; p++) {
            int q = p + by;
            if (q >= 0 && q < ECP) memcpy(e->W[p], w[q], sizeof w[0]);
            else { memset(e->W[p], 0, sizeof w[0]); for (int k = 0; k < ECF; k++) e->C[p][k] = 1; }
        }
        e->d0 = want; e->votes = 0;
    }
}

void echo_run(Echo *e, const float *mic, const float *ref, float *out, float *gain) {
    float a[N], b[N], lx = 0;
    Ec M[ECF], Y[ECF], E[ECF], Z[ECF];
    static float S[ECF]; static Ec G[2][ECF];
    memmove(e->x, e->x + ECB, sizeof(float) * ECB);
    memcpy(e->x + ECB, ref, sizeof(float) * ECB);
    for (int i = 0; i < ECB; i++) lx += ref[i] * ref[i];
    lx /= ECB;
    e->loud = lx > e->loud ? lx : e->loud * 0.98f + 0.02f * lx;
    e->pos = (e->pos + 1) % ECH;
    memset(a, 0, sizeof(float) * ECB); memcpy(a + ECB, mic, sizeof(float) * ECB);
    ec_fft2(e->x, a, e->X[e->pos], M);
    if (e->loud < 1e-9f) { /* the speakers are quiet */
        if (e->quiet++ > ECH + 20) {
            memcpy(out, mic, sizeof(float) * ECB);
            memmove(e->eh, e->eh + ECB, sizeof(float) * ECB); memcpy(e->eh + ECB, out, sizeof(float) * ECB);
            memmove(e->yh, e->yh + ECB, sizeof(float) * ECB); memset(e->yh + ECB, 0, sizeof(float) * ECB);
            for (int k = 0; k < ECF; k++) { gain[k] = e->pg[k] += 0.4f * (1 - e->pg[k]); e->tail[k] = 0; }
            e->near = 1; e->gone *= 0.9f; e->use = 0;
            return;
        }
    } else e->quiet = 0;
    find_delay(e, M, e->X[e->pos]);
#define XP(p) e->X[(e->pos + 2 * ECH - e->d0 - (p)) % ECH]
    memset(Y, 0, sizeof Y); memset(S, 0, sizeof S);
    for (int p = 0; p < ECP; p++) {
        const Ec *x = XP(p), *w = e->W[p]; const float *c = e->C[p];
        for (int k = 0; k < ECF; k++) {
            Y[k].re += x[k].re * w[k].re - x[k].im * w[k].im; Y[k].im += x[k].re * w[k].im + x[k].im * w[k].re;
            S[k] += c[k] * (x[k].re * x[k].re + x[k].im * x[k].im);
        }
    }
    ec_ifft2(Y, NULL, b, NULL);
    float em = 1e-9f, ee = 1e-9f;
    for (int i = 0; i < ECB; i++) { out[i] = mic[i] - b[ECB + i]; em += mic[i] * mic[i]; ee += out[i] * out[i]; }
    float raw[ECB]; memcpy(raw, out, sizeof raw); /* what the filter learns from */
    if (ee > 2 * em && em > 1e-6f * ECB) e->worse++; else if (ee < em) e->worse = 0;
    /* Is there an echo at all? With headphones there is none, and then nothing may be touched. The echo that the filter expects has to look like the microphone. */
    float mb = 0, bb = 1e-9f;
    for (int i = 0; i < ECB; i++) { mb += mic[i] * b[ECB + i]; bb += b[ECB + i] * b[ECB + i]; }
    e->mb += 0.03f * (mb - e->mb); e->mm += 0.03f * (em - e->mm); e->bb += 0.03f * (bb - e->bb);
    if (e->mb > REAL * sqrtf(e->mm * e->bb)) e->real = 400; /* 4 s */
    else if (e->real > 0 && lx > 1e-6f) e->real--;
    float use = e->real && ee <= em ? 1 : 0, u = e->use; /* changes are faded, a jump every 10 ms would buzz */
    for (int i = 0; i < ECB; i++) { u += (use - e->use) / ECB; out[i] = mic[i] + u * (out[i] - mic[i]); }
    e->use = use;
    ee = 1e-9f; for (int i = 0; i < ECB; i++) ee += out[i] * out[i];
    if (e->worse > 15) { /* it keeps making things worse: the room has changed. Start over, but not from nothing */
        e->worse = 0;
        for (int p = 0; p < ECP; p++) for (int k = 0; k < ECF; k++) { e->W[p][k].re *= 0.3f; e->W[p][k].im *= 0.3f; if (e->C[p][k] < 0.05f) e->C[p][k] = 0.05f; }
    }
    memset(a, 0, sizeof(float) * ECB); memcpy(a + ECB, raw, sizeof(float) * ECB);
    memmove(e->eh, e->eh + ECB, sizeof(float) * ECB); memcpy(e->eh + ECB, out, sizeof(float) * ECB);
    memmove(e->yh, e->yh + ECB, sizeof(float) * ECB); memcpy(e->yh + ECB, b + ECB, sizeof(float) * ECB);
    ec_fft2(a, NULL, E, NULL);
    for (int k = 0; k < ECF; k++) {
        float p = E[k].re * E[k].re + E[k].im * E[k].im;
        e->psi[k] += KPSI * (p - e->psi[k]);
        S[k] = 1 / (KHALF * S[k] + e->psi[k] + 1e-6f);
    }
    /* learn. Every part is kept to its own 10 ms, two parts share one transform. */
    const float A2 = KA2;
    for (int p = 0; p < ECP; p += 2) {
        for (int j = 0; j < 2; j++) {
            const Ec *x = XP(p + j); Ec *w = e->W[p + j]; float *c = e->C[p + j];
            for (int k = 0; k < ECF; k++) {
                float g = c[k] * S[k], xx = x[k].re * x[k].re + x[k].im * x[k].im;
                w[k].re += g * (x[k].re * E[k].re + x[k].im * E[k].im);
                w[k].im += g * (x[k].re * E[k].im - x[k].im * E[k].re);
                float z = c[k] * (1 - KHALF * g * xx); if (z < 0) z = 0;
                c[k] = A2 * z + (1 - A2) * KQ * (w[k].re * w[k].re + w[k].im * w[k].im + 1e-7f);
            }
        }
        if (((p >> 1) + e->t) % KCON) continue;
        ec_ifft2(e->W[p], e->W[p + 1], a, b);
        memset(a + ECB, 0, sizeof(float) * ECB); memset(b + ECB, 0, sizeof(float) * ECB);
        ec_fft2(a, b, G[0], G[1]);
        memcpy(e->W[p], G[0], sizeof G[0]); memcpy(e->W[p + 1], G[1], sizeof G[1]);
    }
    e->t++;

    /* what is still left: compare it with the echo that was found */
    for (int i = 0; i < N; i++) { a[i] = e->eh[i] * e->win[i]; b[i] = e->yh[i] * e->win[i]; }
    ec_fft2(a, b, E, Z);
    float tr = 0, te = 0;
    int next = e->t % 25 == 0;
    for (int q = 0; q < NB; q++) {
        float pe = 1e-6f, py = 1e-6f;
        for (int k = edge[q]; k < edge[q + 1]; k++) { pe += E[k].re * E[k].re + E[k].im * E[k].im; py += Z[k].re * Z[k].re + Z[k].im * Z[k].im; }
        /* two answers: a careful one for turning frequencies down, so your voice is not hurt, and a firm one to decide whether you talk at all */
        if (py > 1e-3f * (edge[q + 1] - edge[q])) { float r = pe / py; if (r < e->cur[q]) e->cur[q] = r; }
        if (next) {
            if (e->cur[q] < 1e8f) { memmove(e->mn[q], e->mn[q] + 1, sizeof(float) * 7); e->mn[q][7] = e->cur[q]; }
            float m = 1e9f; for (int i = 0; i < 8; i++) if (e->mn[q][i] < m) m = e->mn[q][i];
            e->leak[q] += 0.5f * (fminf(fmaxf(m * 3, 0.003f), 2) - e->leak[q]); e->cur[q] = 1e9f;
        }
        e->ce[q] += pe; e->cy[q] += py;
        if (next && e->cy[q] > 0.025f * (edge[q + 1] - edge[q])) { /* how much is left of the echo in each quarter second. Talking makes it more, so the low ones tell the truth */
            float s[SLOTS];
            memmove(e->lo[q], e->lo[q] + 1, sizeof(float) * (SLOTS - 1)); e->lo[q][SLOTS - 1] = e->ce[q] / e->cy[q];
            memcpy(s, e->lo[q], sizeof s);
            for (int i = 0; i <= LOW; i++) for (int j = i + 1; j < SLOTS; j++) if (s[j] < s[i]) { float t = s[i]; s[i] = s[j]; s[j] = t; }
            e->firm[q] += 0.5f * (fminf(fmaxf(s[LOW] * OVER, 0.003f), 3) - e->firm[q]);
        }
        if (next) e->ce[q] = e->cy[q] = 0;
        float more = fmaxf(e->firm[q] / e->leak[q], 1);
        for (int k = edge[q]; k < edge[q + 1]; k++) {
            float y = Z[k].re * Z[k].re + Z[k].im * Z[k].im, r = y * e->leak[q];
            e->tail[k] = r > e->tail[k] * 0.8f ? r : e->tail[k] * 0.8f; /* the room rings on */
            r = e->tail[k];
            float p = E[k].re * E[k].re + E[k].im * E[k].im + 1e-9f, g = 1 - 1.5f * r / p;
            g = g < 0.0f ? 0 : g;
            tr += r * more; te += p;
            float o = e->pg[k]; o += (g > o ? 0.6f : 0.75f) * (g - o); e->pg[k] = o;
            gain[k] = o * o > 0.001f ? o : 0.03f;
        }
    }
    if (!e->real) { /* leave the sound alone */
        for (int k = 0; k < ECF; k++) gain[k] = e->pg[k] += 0.4f * (1 - e->pg[k]);
        e->near += 0.3f * (1 - e->near); e->gone *= 0.95f; e->er *= 0.95f;
        return;
    }
    float near = te / (tr + 1e-9f); near = near < 1.5f ? 0 : near > 6 ? 1 : (near - 1.5f) / 4.5f;
    e->near += (near > e->near ? 0.5f : 0.12f) * (near - e->near);
    e->er += 0.05f * (10 * log10f(em / ee) - e->er); e->gone = e->er;
}
