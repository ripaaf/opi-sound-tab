/* OSP 2 audio engine.
 *
 * Everything time-critical lives here so that Python (UI, files, hotkeys) can never make audio stutter.
 *
 *   mic    --\                                      /--> A headphones
 *   extras ---> channel strip --> cables (levels) ----> B stream
 *   pads   --/                                      \--> C aux
 *
 * Extras are devices, or the sound of another program captured directly from Windows (no driver needed).
 *
 * One high-priority thread renders 128-frame blocks at 48 kHz. It is paced by the first working output.
 * Every other device has its own clock, so it goes through a FIFO and a drift-correcting sinc resampler.
 */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define INITGUID
#include <windows.h>
#include <mmsystem.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <audiopolicy.h>
#include <endpointvolume.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <xmmintrin.h>
#include "clean.h"

#define API __declspec(dllexport)
#define SR 48000
#define BLK 128
#define NSTRIP 10 /* mic, extra 1, pads, extra 2 to 8 */
#define NIN 9     /* every strip except the pads */
#define PROBE NIN /* one more input, only used to measure a cable */
static const int IN_STRIP[NIN] = {0, 1, 3, 4, 5, 6, 7, 8, 9};
#define NBUS 7 /* A to F, and the recording */
#define REC 6  /* has no device, only the recorder listens to it */
#define PI 3.14159265358979323846

static inline float clampf(float x, float a, float b) { return x < a ? a : x > b ? b : x; }
static inline float db2lin(float d) { return powf(10.f, d * 0.05f); }
static inline float lin2db(float x) { return 20.f * log10f(x < 1e-7f ? 1e-7f : x); }
static inline float coef(float ms) { return ms <= 0.01f ? 1.f : 1.f - expf(-1000.f / (ms * SR)); }
static double now_s(void) {
    static double inv = 0;
    LARGE_INTEGER t;
    if (inv == 0) { LARGE_INTEGER f; QueryPerformanceFrequency(&f); inv = 1.0 / (double)f.QuadPart; }
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart * inv;
}

static inline int silent(const float *x) {
    __m128 s = _mm_setzero_ps();
    for (int i = 0; i < BLK * 2; i += 4) s = _mm_or_ps(s, _mm_loadu_ps(x + i));
    return !_mm_movemask_ps(_mm_cmpneq_ps(s, _mm_setzero_ps()));
}

/* ------------------------------------------------------------------ parameters */
/* name, default, min, max. Python reads this table, so it is the single source of truth. */
#define STRIP_PARAMS(X) \
    X(gain, 0, -60, 12) X(mute, 0, 0, 1) X(solo, 0, 0, 1) X(pan, 0, -1, 1) X(trim, 0, -20, 40) X(mono, 0, 0, 1) \
    X(routeA, 0, 0, 2) X(routeB, 0, 0, 2) X(routeC, 0, 0, 2) X(routeD, 0, 0, 2) X(routeE, 0, 0, 2) X(routeF, 0, 0, 2) X(routeR, 0, 0, 2) /* cable level, 1 = unchanged */ \
    X(hpf_on, 0, 0, 1) X(hpf, 80, 20, 400) \
    X(nr_on, 0, 0, 1) X(nr, 18, 0, 40) X(iso_on, 0, 0, 1) X(iso, 0.6, 0, 1) X(whis, 1, 0, 1) /* noise removal, or voice isolation with a neural network */ \
    X(aec, 1, 0, 1) X(me, 0, 0, 1) X(room, 0, 0, 1) /* mic only: take out what the speakers play, keep only the voice that was learned, let some of the room through */ \
    X(gate_on, 0, 0, 1) X(gate_thr, -45, -80, 0) X(gate_range, 40, 0, 80) X(gate_att, 2, 0.1, 50) X(gate_hold, 120, 0, 1000) X(gate_rel, 150, 10, 1000) \
    X(eq_on, 0, 0, 1) \
    X(eq1f, 100, 20, 20000) X(eq1g, 0, -18, 18) X(eq1q, 0.7, 0.2, 10) \
    X(eq2f, 250, 20, 20000) X(eq2g, 0, -18, 18) X(eq2q, 1, 0.2, 10) \
    X(eq3f, 700, 20, 20000) X(eq3g, 0, -18, 18) X(eq3q, 1, 0.2, 10) \
    X(eq4f, 2000, 20, 20000) X(eq4g, 0, -18, 18) X(eq4q, 1, 0.2, 10) \
    X(eq5f, 5000, 20, 20000) X(eq5g, 0, -18, 18) X(eq5q, 1, 0.2, 10) \
    X(eq6f, 10000, 20, 20000) X(eq6g, 0, -18, 18) X(eq6q, 0.7, 0.2, 10) \
    X(ds_on, 0, 0, 1) X(ds, 0.5, 0, 1) X(ds_f, 6000, 3000, 10000) \
    X(comp_on, 0, 0, 1) X(comp_thr, -20, -60, 0) X(comp_ratio, 3, 1, 20) X(comp_att, 8, 0.1, 100) X(comp_rel, 120, 10, 1000) X(comp_knee, 6, 0, 24) X(comp_make, 0, 0, 24) \
    X(fx_on, 0, 0, 1) X(pitch, 0, -12, 12) X(tune, 0, 0, 1) X(key, 0, 0, 11) X(scale, 0, 0, 2) \
    X(human, 0, 0, 1) X(aim, 0, 0, 500) X(form, 0, -10, 10) X(expr, 1, 0, 2) X(breath, 0, 0, 1) X(rough, 0, 0, 1) X(vib, 0, 0, 1) X(bright, 0, -1, 1) X(muff, 0, 0, 1) \
    X(ring, 0, 0, 1) X(ring_f, 50, 5, 1500) X(drive, 0, 0, 1) X(crush, 0, 0, 1) X(phone, 0, 0, 1) X(chorus, 0, 0, 1) \
    X(echo_on, 0, 0, 1) X(echo_t, 280, 20, 1000) X(echo_fb, 0.35, 0, 0.92) X(echo_mix, 0.3, 0, 1) \
    X(rev_on, 0, 0, 1) X(rev_size, 0.5, 0, 1) X(rev_decay, 1.6, 0.2, 10) X(rev_damp, 0.4, 0, 1) X(rev_mix, 0.2, 0, 1) \
    X(duck, 0, 0, 30)
#define BUS_PARAMS(X) \
    X(gain, 0, -60, 12) X(mute, 0, 0, 1) X(mono, 0, 0, 1) X(lim_on, 1, 0, 1) X(ceil, -1, -12, 0)
#define GLOBAL_PARAMS(X) \
    X(tap0, 1, 0, 18) X(tap1, 3, 0, 18) X(safety, 1, 0, 3) X(preview, 0, -40, 12)

typedef struct { const char *name; float def, min, max; } PInfo;
#define E(n, d, a, b) S_##n,
enum { STRIP_PARAMS(E) S_N };
#undef E
#define E(n, d, a, b) B_##n,
enum { BUS_PARAMS(E) B_N };
#undef E
#define E(n, d, a, b) G_##n,
enum { GLOBAL_PARAMS(E) G_N };
#undef E
#define T(n, d, a, b) {#n, (float)(d), (float)(a), (float)(b)},
static const PInfo SI[] = {STRIP_PARAMS(T)}, BI[] = {BUS_PARAMS(T)}, GI[] = {GLOBAL_PARAMS(T)};
#undef T

static volatile float SP[NSTRIP][S_N], BP[NBUS][B_N], GP[G_N];
static volatile LONG strip_ver[NSTRIP];

/* scope: 0 strip, 1 bus, 2 global */
API int osp_param_count(int scope) { return scope == 0 ? S_N : scope == 1 ? B_N : G_N; }
API int osp_param_info(int scope, int i, const char **name, float *def, float *mn, float *mx) {
    if (i < 0 || i >= osp_param_count(scope)) return -1;
    const PInfo *p = scope == 0 ? &SI[i] : scope == 1 ? &BI[i] : &GI[i];
    *name = p->name; *def = p->def; *mn = p->min; *mx = p->max;
    return 0;
}
API int osp_set(int scope, int idx, int i, float v) {
    if (i < 0 || i >= osp_param_count(scope) || !isfinite(v)) return -1;
    if (scope == 0) {
        if (idx < 0 || idx >= NSTRIP) return -1;
        SP[idx][i] = clampf(v, SI[i].min, SI[i].max);
        InterlockedIncrement(&strip_ver[idx]);
    } else if (scope == 1) {
        if (idx < 0 || idx >= NBUS) return -1;
        BP[idx][i] = clampf(v, BI[i].min, BI[i].max);
    } else GP[i] = clampf(v, GI[i].min, GI[i].max);
    return 0;
}

/* ------------------------------------------------------------------ FFT */
typedef struct { float re, im; } Cx;
static Cx tw2048[1024];
static void fft(Cx *a, int n, int inverse) {
    for (int i = 1, j = 0; i < n; i++) {
        int bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) { Cx t = a[i]; a[i] = a[j]; a[j] = t; }
    }
    for (int len = 2; len <= n; len <<= 1) {
        int half = len / 2, step = 2048 / len;
        for (int i = 0; i < n; i += len)
            for (int k = 0; k < half; k++) {
                Cx w = tw2048[k * step];
                if (inverse) w.im = -w.im;
                Cx *u = &a[i + k], *v = &a[i + k + half];
                float re = v->re * w.re - v->im * w.im, im = v->re * w.im + v->im * w.re;
                v->re = u->re - re; v->im = u->im - im;
                u->re += re; u->im += im;
            }
    }
}

/* ------------------------------------------------------------------ sinc resampler (also used offline) */
#define TAPS 32
#define PHASES 256
static float sinc_tab[PHASES + 1][TAPS];
static double bessel0(double x) {
    double s = 1, t = 1;
    for (int k = 1; k < 30; k++) { t *= (x / (2 * k)) * (x / (2 * k)); s += t; }
    return s;
}
static void init_tables(void) {
    for (int i = 0; i < 1024; i++) {
        tw2048[i].re = (float)cos(-2 * PI * i / 2048);
        tw2048[i].im = (float)sin(-2 * PI * i / 2048);
    }
    for (int p = 0; p <= PHASES; p++) {
        double sum = 0, frac = (double)p / PHASES;
        for (int t = 0; t < TAPS; t++) {
            double x = t - (TAPS / 2 - 1) - frac;
            double s = fabs(x) < 1e-9 ? 1 : sin(PI * x) / (PI * x);
            double r = x / (TAPS / 2);
            double w = fabs(r) >= 1 ? 0 : bessel0(7.0 * sqrt(1 - r * r)) / bessel0(7.0);
            sinc_tab[p][t] = (float)(s * w);
            sum += s * w;
        }
        for (int t = 0; t < TAPS; t++) sinc_tab[p][t] /= (float)sum;
    }
}
typedef struct { float h[TAPS * 2][2]; int i; double pos; } Rs;
static inline void rs_push(Rs *r, const float *f) {
    r->h[r->i][0] = r->h[r->i + TAPS][0] = f[0];
    r->h[r->i][1] = r->h[r->i + TAPS][1] = f[1];
    r->i = (r->i + 1) & (TAPS - 1);
}
static inline void rs_get(const Rs *r, double frac, float *o) {
    float (*h)[2] = (float (*)[2])r->h[r->i];
    if (frac < 1e-9) { o[0] = h[TAPS / 2 - 1][0]; o[1] = h[TAPS / 2 - 1][1]; return; } /* exactly on a sample */
    double p = frac * PHASES;
    int k = (int)p;
    float a = (float)(p - k);
    if (k >= PHASES) { k = PHASES - 1; a = 1; }
    const float *t0 = sinc_tab[k], *t1 = sinc_tab[k + 1];
    __m128 va = _mm_set1_ps(a), s = _mm_setzero_ps();
    for (int t = 0; t < TAPS; t += 4) {
        __m128 c = _mm_loadu_ps(t0 + t);
        c = _mm_add_ps(c, _mm_mul_ps(va, _mm_sub_ps(_mm_loadu_ps(t1 + t), c)));
        s = _mm_add_ps(s, _mm_add_ps(_mm_mul_ps(_mm_unpacklo_ps(c, c), _mm_loadu_ps(h[t])), _mm_mul_ps(_mm_unpackhi_ps(c, c), _mm_loadu_ps(h[t + 2]))));
    }
    _mm_storel_pi((__m64 *)o, _mm_add_ps(s, _mm_movehl_ps(s, s)));
}
/* Offline conversion with proper anti-aliasing. Stereo interleaved. Returns the number of frames written. */
API int osp_resample(const float *in, int n, double from, double to, float *out, int cap) {
    double step = from / to, cut = step > 1 ? 1 / step : 1;
    int half = (int)ceil(24 / cut), m = (int)(n / step);
    if (m > cap) m = cap;
    double ib = 1 / bessel0(8.0);
    int tabn = 4096;
    float *tab = malloc(sizeof(float) * (tabn + 2));
    if (!tab) return -1;
    for (int i = 0; i <= tabn + 1; i++) {
        double r = (double)i / tabn, x = r * half * cut;
        double w = r >= 1 ? 0 : bessel0(8.0 * sqrt(1 - r * r)) * ib;
        tab[i] = (float)((x < 1e-9 ? 1 : sin(PI * x) / (PI * x)) * w * cut);
    }
    /* Rates like 44100 and 96000 repeat after a few hundred samples, so every filter position can be prepared once */
    int f = (int)from, g = (int)to;
    while (g) { int q = f % g; f = g; g = q; }
    int up = f > 0 ? (int)to / f : 0, dn = f > 0 ? (int)from / f : 0, w = (half * 2 + 3) & ~3;
    float *ph = from == (int)from && to == (int)to && up <= 2000 && (int64_t)up * w < 4000000 && m > up ? malloc(sizeof(float) * (size_t)up * w) : NULL;
    if (ph) {
        for (int p = 0; p < up; p++)
            for (int k = 0; k < w; k++) {
                double q = fabs(k - half + 1 - (double)p / up) / half * tabn;
                int qi = (int)q;
                ph[p * w + k] = qi > tabn ? 0 : tab[qi] + (float)(q - qi) * (tab[qi + 1] - tab[qi]);
            }
        for (int i = 0; i < m; i++) {
            int64_t at = (int64_t)i * dn;
            int a = (int)(at / up) - half + 1;
            const float *c = ph + (at % up) * w;
            if (a >= 0 && a + w <= n) {
                __m128 s = _mm_setzero_ps();
                const float *q = in + (size_t)a * 2;
                for (int k = 0; k < w; k += 4) {
                    __m128 v = _mm_loadu_ps(c + k);
                    s = _mm_add_ps(s, _mm_add_ps(_mm_mul_ps(_mm_unpacklo_ps(v, v), _mm_loadu_ps(q + k * 2)), _mm_mul_ps(_mm_unpackhi_ps(v, v), _mm_loadu_ps(q + k * 2 + 4))));
                }
                _mm_storel_pi((__m64 *)(out + (size_t)i * 2), _mm_add_ps(s, _mm_movehl_ps(s, s)));
            } else {
                float l = 0, r = 0;
                for (int k = 0; k < w; k++) if (a + k >= 0 && a + k < n) { l += c[k] * in[(a + k) * 2]; r += c[k] * in[(a + k) * 2 + 1]; }
                out[i * 2] = l; out[i * 2 + 1] = r;
            }
        }
        free(ph); free(tab);
        return m;
    }
    for (int i = 0; i < m; i++) {
        double c = i * step;
        int a = (int)floor(c) - half + 1, b = (int)floor(c) + half;
        float l = 0, r = 0;
        if (a < 0) a = 0;
        if (b >= n) b = n - 1;
        for (int k = a; k <= b; k++) {
            double q = fabs(k - c) / half * tabn;
            int qi = (int)q;
            if (qi > tabn) continue;
            float g = tab[qi] + (float)(q - qi) * (tab[qi + 1] - tab[qi]);
            l += g * in[k * 2]; r += g * in[k * 2 + 1];
        }
        out[i * 2] = l; out[i * 2 + 1] = r;
    }
    free(tab);
    return m;
}

/* ------------------------------------------------------------------ filters */
typedef struct { double b0, b1, b2, a1, a2, z[2][2]; } Bq;
static inline float bq(Bq *f, int c, float x) {
    double y = f->b0 * x + f->z[c][0];
    f->z[c][0] = f->b1 * x - f->a1 * y + f->z[c][1];
    f->z[c][1] = f->b2 * x - f->a2 * y;
    return (float)y;
}
enum { LP, HP, PEAK, LSH, HSH };
static void bq_set(Bq *f, int type, double fr, double g, double q) {
    double w = 2 * PI * (fr > 23000 ? 23000 : fr) / SR, c = cos(w), s = sin(w), al = s / (2 * q), A = pow(10, g / 40);
    double b0, b1, b2, a0, a1, a2, sa = 2 * sqrt(A) * al;
    switch (type) {
    case LP: b0 = b2 = (1 - c) / 2; b1 = 1 - c; a0 = 1 + al; a1 = -2 * c; a2 = 1 - al; break;
    case HP: b0 = b2 = (1 + c) / 2; b1 = -(1 + c); a0 = 1 + al; a1 = -2 * c; a2 = 1 - al; break;
    case PEAK: b0 = 1 + al * A; b1 = a1 = -2 * c; b2 = 1 - al * A; a0 = 1 + al / A; a2 = 1 - al / A; break;
    case LSH:
        b0 = A * ((A + 1) - (A - 1) * c + sa); b1 = 2 * A * ((A - 1) - (A + 1) * c); b2 = A * ((A + 1) - (A - 1) * c - sa);
        a0 = (A + 1) + (A - 1) * c + sa; a1 = -2 * ((A - 1) + (A + 1) * c); a2 = (A + 1) + (A - 1) * c - sa; break;
    default:
        b0 = A * ((A + 1) + (A - 1) * c + sa); b1 = -2 * A * ((A - 1) + (A + 1) * c); b2 = A * ((A + 1) + (A - 1) * c - sa);
        a0 = (A + 1) - (A - 1) * c + sa; a1 = 2 * ((A - 1) - (A + 1) * c); a2 = (A + 1) - (A - 1) * c - sa;
    }
    f->b0 = b0 / a0; f->b1 = b1 / a0; f->b2 = b2 / a0; f->a1 = a1 / a0; f->a2 = a2 / a0;
}
/* EQ curve in dB for the UI, so the drawing always matches the sound */
API void osp_eq_curve(int s, const float *freqs, float *out, int n) {
    for (int i = 0; i < n; i++) out[i] = 0;
    if (s < 0 || s >= NSTRIP) return;
    for (int b = 0; b < 6; b++) {
        Bq f;
        int o = S_eq1f + b * 3;
        bq_set(&f, b == 0 ? LSH : b == 5 ? HSH : PEAK, SP[s][o], SP[s][o + 1], SP[s][o + 2]);
        for (int i = 0; i < n; i++) {
            double w = 2 * PI * freqs[i] / SR, c1 = cos(w), s1 = sin(w), c2 = cos(2 * w), s2 = sin(2 * w);
            double nr = f.b0 + f.b1 * c1 + f.b2 * c2, ni = f.b1 * s1 + f.b2 * s2;
            double dr = 1 + f.a1 * c1 + f.a2 * c2, di = f.a1 * s1 + f.a2 * s2;
            out[i] += (float)(10 * log10((nr * nr + ni * ni) / (dr * dr + di * di) + 1e-12));
        }
    }
}

/* ------------------------------------------------------------------ noise reduction (512-point STFT, hop = one block) */
#define NRN 512
typedef struct {
    float in[NRN][2], out[NRN][2];
    float S[NRN / 2 + 1], Smin[NRN / 2 + 1], Stmp[NRN / 2 + 1], N[NRN / 2 + 1], P[NRN / 2 + 1], prev[NRN / 2 + 1];
    int frame;
} Nr;
static float nr_win[NRN];
static void nr_process(Nr *n, float *x, float amount_db) {
    Cx a[NRN];
    float G[NRN / 2 + 1], H[NRN / 2 + 1], floorg = db2lin(-amount_db);
    memmove(n->in, n->in + BLK, sizeof(float) * 2 * (NRN - BLK));
    memcpy(n->in + NRN - BLK, x, sizeof(float) * 2 * BLK);
    for (int i = 0; i < NRN; i++) { a[i].re = n->in[i][0] * nr_win[i]; a[i].im = n->in[i][1] * nr_win[i]; }
    fft(a, NRN, 0);
    n->frame++;
    for (int k = 0; k <= NRN / 2; k++) {
        /* L and R travel as real and imaginary parts; the power of both channels is the sum of mirrored bins */
        Cx p = a[k], q = a[(NRN - k) & (NRN - 1)];
        float pw = 0.5f * (p.re * p.re + p.im * p.im + q.re * q.re + q.im * q.im) + 1e-9f;
        n->S[k] = n->frame < 3 ? pw : 0.85f * n->S[k] + 0.15f * pw;
        { /* minima-controlled noise tracking */
            if (n->frame < 3) { n->Smin[k] = n->Stmp[k] = n->S[k]; n->N[k] = pw; }
            if (n->S[k] < n->Smin[k]) n->Smin[k] = n->S[k];
            if (n->S[k] < n->Stmp[k]) n->Stmp[k] = n->S[k];
            if (n->frame % 700 == 0) { n->Smin[k] = n->Stmp[k]; n->Stmp[k] = n->S[k]; }
            float speech = n->S[k] > 5.f * n->Smin[k] ? 1.f : 0.f;
            n->P[k] = speech > 0 ? 1.f : 0.85f * n->P[k]; /* freeze at once, or word onsets count as noise */
            float al = 0.95f + 0.05f * n->P[k];
            n->N[k] = al * n->N[k] + (1 - al) * pw;
        }
        float gam = pw / (1.4f * n->N[k] + 1e-9f);
        if (gam > 1000.f) gam = 1000.f;
        float xi = 0.96f * n->prev[k] + 0.04f * (gam > 1 ? gam - 1 : 0);
        G[k] = xi / (1 + xi);
        n->prev[k] = G[k] * G[k] * gam;
    }
    for (int k = 0; k <= NRN / 2; k++) {
        int l = k ? k - 1 : 0, r = k < NRN / 2 ? k + 1 : k;
        H[k] = 0.25f * G[l] + 0.5f * G[k] + 0.25f * G[r];
        if (H[k] < floorg) H[k] = floorg;
    }
    for (int k = 0; k < NRN; k++) {
        float g = H[k <= NRN / 2 ? k : NRN - k];
        a[k].re *= g; a[k].im *= g;
    }
    fft(a, NRN, 1);
    for (int i = 0; i < NRN; i++) {
        n->out[i][0] += a[i].re * nr_win[i] * (0.5f / NRN);
        n->out[i][1] += a[i].im * nr_win[i] * (0.5f / NRN);
    }
    memcpy(x, n->out, sizeof(float) * 2 * BLK);
    memmove(n->out, n->out + BLK, sizeof(float) * 2 * (NRN - BLK));
    memset(n->out + NRN - BLK, 0, sizeof(float) * 2 * BLK);
}

/* ------------------------------------------------------------------ pitch shifter: splices on matching waveform cycles */
#define PSZ 8192
#define PXF 256
#define PLMIN 400
#define PLMAX 1100
typedef struct {
    float b[PSZ][2];
    uint32_t w;
    double rp, rp2;
    int xf;
    /* pitch detector for hard tune */
    float dec[1024], acc;
    int di, dcount;
    float f0, ratio;
    Bq lp;
} Ps;
static inline float herm(float a, float b, float c, float d, float t) {
    float c1 = 0.5f * (c - a), c2 = a - 2.5f * b + 2 * c - 0.5f * d, c3 = 0.5f * (d - a) + 1.5f * (b - c);
    return ((c3 * t + c2) * t + c1) * t + b;
}
static inline void ps_read(Ps *p, double pos, float *o) {
    uint32_t i = (uint32_t)(int64_t)floor(pos);
    float t = (float)(pos - floor(pos));
    for (int c = 0; c < 2; c++)
        o[c] = herm(p->b[(i - 1) & (PSZ - 1)][c], p->b[i & (PSZ - 1)][c], p->b[(i + 1) & (PSZ - 1)][c], p->b[(i + 2) & (PSZ - 1)][c], t);
}
static float ps_corr(Ps *p, uint32_t base, int off, int step) {
    float c = 0, e = 1e-6f;
    for (int i = 0; i < PXF; i += step) {
        uint32_t a = (base + i) & (PSZ - 1), b = (base + (uint32_t)(off + i)) & (PSZ - 1);
        float u = p->b[a][0] + p->b[a][1], v = p->b[b][0] + p->b[b][1];
        c += u * v; e += v * v;
    }
    return c / sqrtf(e);
}
static double ps_find(Ps *p, double from, int dir) {
    float best = -1e9f;
    int bl = PLMIN;
    uint32_t base = (uint32_t)(int64_t)from;
    for (int lag = PLMIN; lag <= PLMAX; lag += 4) {
        float c = ps_corr(p, base, dir * lag, 3);
        if (c > best) { best = c; bl = lag; }
    }
    best = -1e9f;
    int mid = bl;
    for (int lag = mid - 4; lag <= mid + 4; lag++) {
        float c = ps_corr(p, base, dir * lag, 1);
        if (c > best) { best = c; bl = lag; }
    }
    /* sub-sample splice, otherwise the pitch drifts by the rounding error of every jump */
    float a = ps_corr(p, base, dir * (bl - 1), 1), c = ps_corr(p, base, dir * (bl + 1), 1), d = a - 2 * best + c;
    double fr = fabsf(d) < 1e-9f ? 0 : 0.5 * (a - c) / d;
    if (fr > 0.5 || fr < -0.5) fr = 0;
    return from + dir * (bl + fr);
}
static void ps_detect(Ps *p) {
    float x[1024], best = 0, r0 = 1e-9f, ac[180];
    for (int i = 0; i < 1024; i++) x[i] = p->dec[(p->di + i) & 1023];
    for (int i = 0; i < 700; i++) r0 += x[i] * x[i];
    if (r0 < 700 * 1e-5f) { p->f0 = 0; return; }
    int bl = 0;
    for (int lag = 11; lag < 180; lag++) { /* 67 Hz to 1090 Hz at 12 kHz */
        float c = 0, e = 1e-9f;
        for (int i = 0; i < 700; i++) { c += x[i] * x[i + lag]; e += x[i + lag] * x[i + lag]; }
        ac[lag] = c / sqrtf(r0 * e);
        if (ac[lag] > best) best = ac[lag];
    }
    if (best < 0.6f) { p->f0 = 0; return; }
    for (int lag = 12; lag < 179; lag++) /* first strong peak, to avoid octave errors */
        if (ac[lag] > 0.9f * best && ac[lag] >= ac[lag - 1] && ac[lag] >= ac[lag + 1]) { bl = lag; break; }
    if (!bl) { p->f0 = 0; return; }
    float a = ac[bl - 1], b = ac[bl], c = ac[bl + 1], d = a - 2 * b + c;
    p->f0 = 12000.f / (bl + (fabsf(d) < 1e-9f ? 0 : 0.5f * (a - c) / d));
}
static float ps_tune(float f0, int key, int scale) {
    static const int masks[3] = {0xFFF, 0xAB5, 0x5AD}; /* chromatic, major, natural minor */
    if (f0 <= 0) return 0;
    float note = 69 + 12 * log2f(f0 / 440.f), best = 99;
    int m = (int)floorf(note + 0.5f);
    for (int k = m - 3; k <= m + 3; k++)
        if (masks[scale] >> (((k - key) % 12 + 12) % 12) & 1 && fabsf(k - note) < fabsf(best)) best = k - note;
    return best;
}
static void ps_process(Ps *p, float *x, float semis, float tune, int key, int scale) {
    for (int i = 0; i < BLK; i++) {
        p->b[p->w & (PSZ - 1)][0] = x[i * 2];
        p->b[p->w & (PSZ - 1)][1] = x[i * 2 + 1];
        p->w++;
        if (tune > 0.01f) {
            float d = bq(&p->lp, 0, 0.5f * (x[i * 2] + x[i * 2 + 1]));
            if (++p->dcount % 4 == 0) { p->dec[p->di] = d; p->di = (p->di + 1) & 1023; }
        }
    }
    if (tune > 0.01f && p->dcount >= 512) { p->dcount = 0; ps_detect(p); }
    float want = semis + (tune > 0.01f ? tune * ps_tune(p->f0, key, scale) : 0);
    float r = powf(2.f, want / 12.f);
    p->ratio += (r - p->ratio) * 0.5f;
    double ratio = p->ratio, dmin = PXF * (ratio > 1 ? ratio : 1) + 8, dmax = dmin + PLMAX + 200;
    for (int i = 0; i < BLK; i++) {
        double w = (double)(int64_t)p->w - BLK + i + 1;
        if (w < p->rp || w - p->rp > PSZ - 1200) { p->rp = w - dmin - 200; p->xf = 0; }
        double d = w - p->rp;
        if (!p->xf) {
            if (d < dmin) { p->rp2 = ps_find(p, p->rp, -1); p->xf = PXF; }
            else if (d > dmax) { p->rp2 = ps_find(p, p->rp, 1); p->xf = PXF; }
        }
        float o[2];
        ps_read(p, p->rp, o);
        if (p->xf) {
            float q[2], t = 1.f - (float)p->xf / PXF;
            ps_read(p, p->rp2, q);
            t = 0.5f - 0.5f * cosf((float)PI * t);
            o[0] += t * (q[0] - o[0]); o[1] += t * (q[1] - o[1]);
            p->rp2 += ratio;
            if (--p->xf == 0) p->rp = p->rp2 - ratio;
        }
        p->rp += ratio;
        x[i * 2] = o[0]; x[i * 2 + 1] = o[1];
    }
}

#include "voice.h"

/* ------------------------------------------------------------------ reverb: 8-line feedback delay network */
#define RL 8
#define RSZ 8192
typedef struct { float d[RL][RSZ], lp[RL], ap[2][2][1024]; int w; Bq hp; } Rev;
static const int rev_len[RL] = {1433, 1601, 1867, 2053, 2251, 2399, 2687, 2903};
static void rev_process(Rev *r, float *x, float size, float decay, float damp, float mix) {
    int len[RL];
    float g[RL], dc = 0.05f + 0.93f * (1 - damp), dry = mix < 0.5f ? 1 : 2 * (1 - mix), wet = (mix < 0.5f ? 2 * mix : 1) * 0.7f;
    for (int i = 0; i < RL; i++) {
        len[i] = (int)(rev_len[i] * (0.35f + 1.6f * size));
        g[i] = powf(10.f, -3.f * len[i] / (decay * SR));
    }
    for (int n = 0; n < BLK; n++) {
        float in[2] = {bq(&r->hp, 0, x[n * 2]), bq(&r->hp, 1, x[n * 2 + 1])}, o[RL], s = 0;
        for (int c = 0; c < 2; c++)
            for (int k = 0; k < 2; k++) { /* two allpasses per side smear the attack */
                int dl = (k ? 337 : 142) + c * 23;
                float *b = r->ap[c][k], z = b[(r->w - dl) & 1023], v = in[c] - 0.6f * z;
                b[r->w & 1023] = v;
                in[c] = z + 0.6f * v;
            }
        for (int i = 0; i < RL; i++) {
            float v = r->d[i][(r->w - len[i]) & (RSZ - 1)];
            r->lp[i] += dc * (v - r->lp[i]);
            o[i] = r->lp[i] * g[i];
            s += o[i];
        }
        s *= 2.f / RL; /* Householder matrix keeps the energy constant */
        for (int i = 0; i < RL; i++) r->d[i][r->w & (RSZ - 1)] = o[i] - s + in[i & 1] * 0.5f;
        r->w++;
        x[n * 2] = x[n * 2] * dry + wet * (o[0] - o[2] + o[4] - o[6]);
        x[n * 2 + 1] = x[n * 2 + 1] * dry + wet * (o[1] - o[3] + o[5] - o[7]);
    }
}

/* ------------------------------------------------------------------ voice isolation: RNNoise (native/rnnoise), a neural network that was trained on voices, keyboards, fans, ... */
typedef struct DenoiseState DenoiseState;
typedef struct RNNModel RNNModel;
RNNModel *rnnoise_model_from_buffer(const void *ptr, int len);
DenoiseState *rnnoise_create(RNNModel *model);
#include "whisper.h"
float rnnoise_process_whisper(DenoiseState *st, float *out, const float *in, Whisper *wh);
extern const unsigned char rnn_blob[], rnn_blob_end[];
#define ISN 480
typedef struct { float in[ISN], out[ISN], next[ISN], g, tg, lvl, vad, soft, lift; int n, hold; Whisper wh; } Iso;
static DenoiseState *ISO[NSTRIP]; /* outside the strip, which may be wiped */
static void iso_process(Iso *q, DenoiseState *st, float *x, float strict, float whis) {
    float up = coef(4), dn = coef(45);
    for (int i = 0; i < BLK; i++) {
        q->in[q->n] = 0.5f * (x[i * 2] + x[i * 2 + 1]) * 32768.f;
        q->g += (q->tg > q->g ? up : dn) * (q->tg - q->g);
        x[i * 2] = x[i * 2 + 1] = q->out[q->n] * q->g;
        if (++q->n < ISN) continue;
        q->n = 0;
        memcpy(q->out, q->next, sizeof q->out); /* 10 ms later than it could be, so the first letter of a word is not cut */
        q->wh.amt = whis;
        q->wh.lvl = fmaxf(q->lvl - 38 + 16 * strict, -62);
        q->vad = rnnoise_process_whisper(st, q->next, q->in, &q->wh);
        float e = 0;
        for (int k = 0; k < ISN; k++) { q->next[k] *= 1.f / 32768.f; e += q->next[k] * q->next[k]; }
        e = 10 * log10f(e / ISN + 1e-10f);
        /* Between words everything is shut. A sound opens it only if it is a voice, and not far quieter than yours (a TV, someone in the next room). */
        if (q->vad > 0.6f && e > q->lvl) q->lvl += 0.2f * (e - q->lvl);
        else if (q->lvl > -75) q->lvl -= 0.006f;
        float lim = q->lvl - 34 + 22 * strict; /* loud enough to be you. Once open, soft word endings may be 18 dB quieter */
        int voice = q->hold > 0 ? q->vad > 0.15f + 0.3f * strict && e > lim - 18 : q->vad > 0.3f + 0.35f * strict && e > lim;
        if (voice) q->hold = 28 - (int)(12 * strict); else if (q->hold > 0) q->hold--;
        if (q->wh.open && q->hold < 12) q->hold = 12;
        /* a whisper is far quieter than a voice: bring it up to 10 dB closer, slowly, and only while nothing is spoken aloud */
        float want = 0;
        if (q->wh.whispering && q->lvl > -60) {
            if (q->wh.open) q->soft += (q->soft < -90 ? 1 : 0.05f) * (e - q->soft);
            want = fminf(fmaxf(q->lvl - 8 - q->soft, 0), 10);
        } else q->soft = -100;
        q->lift += (want > q->lift ? 0.05f : 0.3f) * (want - q->lift);
        q->tg = q->hold > 0 ? db2lin(q->lift) : db2lin(-90 * strict);
    }
}

/* ------------------------------------------------------------------ channel strip */
#define ESZ 65536
typedef struct {
    LONG ver;
    Bq hp1, hp2, eq[6], ds, ph1, ph2, elp, mf1, mf2;
    Nr nr;
    Ps ps;
    Hv hv;
    Iso iso;
    Rev rev;
    float genv, ggain, dsh, dsf, dsg, cgr;
    int ghold, gopen;
    double ringph, chph;
    float crush_h[2], crush_ph;
    float cho[4096][2], echo[ESZ][2], etime;
    uint32_t cw, ew;
    float g[NBUS][2], duckg;
    int chain, dip, idle;
    /* meters */
    float pin, pk[2], gr, gate, env;
} Strip;
static Strip ST[NSTRIP];

#define NSCOPE (NSTRIP + NBUS)
static float scope[NSCOPE][4096];
static volatile uint32_t scope_w;

static void strip_coefs(Strip *s, const float *p) {
    bq_set(&s->hp1, HP, p[S_hpf], 0, 0.541); /* 4th-order Butterworth */
    bq_set(&s->hp2, HP, p[S_hpf], 0, 1.307);
    for (int b = 0; b < 6; b++)
        bq_set(&s->eq[b], b == 0 ? LSH : b == 5 ? HSH : PEAK, p[S_eq1f + b * 3], p[S_eq1g + b * 3], p[S_eq1q + b * 3]);
    bq_set(&s->ds, HP, p[S_ds_f], 0, 0.707);
    bq_set(&s->ph1, HP, 420, 0, 0.8);
    bq_set(&s->ph2, LP, 3100, 0, 0.9);
    bq_set(&s->elp, LP, 5200, 0, 0.6);
    bq_set(&s->ps.lp, LP, 1100, 0, 0.7);
    bq_set(&s->rev.hp, HP, 160, 0, 0.7);
    bq_set(&s->hv.lp, LP, 900, 0, 0.7);
    bq_set(&s->hv.lo, LSH, 230, -5 * p[S_bright], 0.7);
    bq_set(&s->hv.hi, HSH, 3200, 9 * p[S_bright], 0.7);
    bq_set(&s->mf1, LP, 14000 * pow(0.028, p[S_muff]), 0, 0.541);
    bq_set(&s->mf2, LP, 14000 * pow(0.028, p[S_muff]), 0, 1.307);
}

static Clean *CL;              /* the microphone's cleaner */
static float spk[BLK];         /* what the speakers play right now */
static int offline;
static void strip_process(int idx, float *x) {
    Strip *s = &ST[idx];
    float p[S_N];
    LONG v = strip_ver[idx];
    for (int i = 0; i < S_N; i++) p[i] = SP[idx][i];
    if (v != s->ver) { strip_coefs(s, p); s->ver = v; }

    float tg = db2lin(p[S_trim]), pin = 0;
    for (int i = 0; i < BLK; i++) {
        float l = x[i * 2] * tg, r = x[i * 2 + 1] * tg;
        if (p[S_mono] > 0.5f) l = r = 0.5f * (l + r);
        x[i * 2] = l; x[i * 2 + 1] = r;
        float a = fmaxf(fabsf(l), fabsf(r));
        if (a > pin) pin = a;
    }
    if (pin > s->pin) s->pin = pin;

    if (p[S_hpf_on] > 0.5f)
        for (int i = 0; i < BLK * 2; i++) x[i] = bq(&s->hp2, i & 1, bq(&s->hp1, i & 1, x[i]));

    /* Switching these changes the latency, so the switch hides behind a very short dip */
    int fx = p[S_fx_on] > 0.5f, hv_on = fx && p[S_human] > 0.5f;
    int cl = !idx && CL, want = p[S_iso_on] > 0.5f && (cl || ISO[idx]) ? 1 : p[S_nr_on] > 0.5f ? 2 : 0;
    if (cl) want |= (p[S_aec] > 0.5f ? 16 : 0) | (p[S_me] > 0.5f ? 32 : 0);
    want |= hv_on ? 4 : fx && (fabsf(p[S_pitch]) > 0.01f || p[S_tune] > 0.01f) ? 8 : 0;
    int swap = 0;
    if (want != s->chain) {
        if (s->dip == 0) s->dip = 1;
        else { if (cl && !(s->chain & 49)) clean_fresh(CL); s->chain = want; s->dip = 0; swap = 1; }
    }
    if (cl && s->chain & 49) {
        CleanSet q = {s->chain & 16 ? 1.f : 0, s->chain & 1 ? 1.f : 0, p[S_iso], p[S_whis], s->chain & 32 ? 1.f : 0, p[S_room]};
        clean_block(CL, x, spk, BLK, &q, offline);
        if (s->chain & 2) nr_process(&s->nr, x, p[S_nr]);
    } else if (s->chain & 1) iso_process(&s->iso, ISO[idx], x, p[S_iso], p[S_whis]);
    else if (s->chain & 2) nr_process(&s->nr, x, p[S_nr]);

    /* gate */
    float gr_gate = 1;
    if (p[S_gate_on] > 0.5f) {
        float thr = db2lin(p[S_gate_thr]), thr2 = thr * 0.63f, rng = db2lin(-p[S_gate_range]);
        float ca = coef(p[S_gate_att]), cr = coef(p[S_gate_rel]), ce = coef(15);
        int hold = (int)(p[S_gate_hold] * SR / 1000);
        for (int i = 0; i < BLK; i++) {
            float a = fmaxf(fabsf(x[i * 2]), fabsf(x[i * 2 + 1]));
            s->genv = a > s->genv ? a : s->genv + ce * (a - s->genv);
            if (s->genv > thr) { s->gopen = 1; s->ghold = hold; }
            else if (s->genv < thr2) { if (s->ghold > 0) s->ghold--; else s->gopen = 0; }
            float t = s->gopen ? 1.f : rng;
            s->ggain += (t > s->ggain ? ca : cr) * (t - s->ggain);
            x[i * 2] *= s->ggain; x[i * 2 + 1] *= s->ggain;
        }
        gr_gate = s->ggain;
    } else { s->ggain = 1; s->gopen = 1; }
    s->gate = gr_gate;

    if (p[S_eq_on] > 0.5f)
        for (int b = 0; b < 6; b++)
            if (fabsf(p[S_eq1g + b * 3]) > 0.05f)
                for (int i = 0; i < BLK * 2; i++) x[i] = bq(&s->eq[b], i & 1, x[i]);

    if (p[S_ds_on] > 0.5f) { /* turns down only the harsh band, only while it dominates */
        float ca = coef(1), cr = coef(60);
        for (int i = 0; i < BLK; i++) {
            float hl = bq(&s->ds, 0, x[i * 2]), hr = bq(&s->ds, 1, x[i * 2 + 1]);
            float h = fmaxf(fabsf(hl), fabsf(hr)), f = fmaxf(fabsf(x[i * 2]), fabsf(x[i * 2 + 1]));
            s->dsh += (h > s->dsh ? ca : cr) * (h - s->dsh);
            s->dsf += (f > s->dsf ? ca : cr) * (f - s->dsf);
            float over = s->dsh / (s->dsf + 1e-5f) - 0.35f;
            float t = s->dsh > 0.004f && over > 0 ? clampf(1 - p[S_ds] * over * 2.6f, 0.12f, 1) : 1;
            s->dsg += coef(t < s->dsg ? 1 : 40) * (t - s->dsg);
            x[i * 2] -= hl * (1 - s->dsg); x[i * 2 + 1] -= hr * (1 - s->dsg);
        }
    }

    float grmin = 0;
    if (p[S_comp_on] > 0.5f) {
        float thr = p[S_comp_thr], sl = 1 - 1 / p[S_comp_ratio], kn = p[S_comp_knee], ca = coef(p[S_comp_att]), cr = coef(p[S_comp_rel]), mk = p[S_comp_make];
        for (int i = 0; i < BLK; i++) {
            float o = lin2db(fmaxf(fabsf(x[i * 2]), fabsf(x[i * 2 + 1]))) - thr, t;
            if (kn > 0.1f && fabsf(o) * 2 < kn) t = sl * (o + kn / 2) * (o + kn / 2) / (2 * kn);
            else t = o > 0 ? sl * o : 0;
            s->cgr += (t > s->cgr ? ca : cr) * (t - s->cgr);
            float g = db2lin(mk - s->cgr);
            x[i * 2] *= g; x[i * 2 + 1] *= g;
            if (s->cgr > grmin) grmin = s->cgr;
        }
    } else s->cgr = 0;
    if (grmin > s->gr) s->gr = grmin;

    if (idx == 0 || s->chain & 4) hv_listen(&s->hv, x);
    if (s->chain & 4) hv_process(&s->hv, x, p);
    else if (s->chain & 8) ps_process(&s->ps, x, p[S_pitch], p[S_tune], (int)p[S_key], (int)p[S_scale]);
    if (p[S_fx_on] > 0.5f) {
        if (p[S_ring] > 0.01f) {
            double inc = 2 * PI * p[S_ring_f] / SR;
            for (int i = 0; i < BLK; i++) {
                float m = 1 - p[S_ring] + p[S_ring] * 1.4f * (float)sin(s->ringph);
                s->ringph += inc;
                x[i * 2] *= m; x[i * 2 + 1] *= m;
            }
            if (s->ringph > 2 * PI) s->ringph = fmod(s->ringph, 2 * PI);
        }
        if (p[S_crush] > 0.01f) {
            float c = p[S_crush], hold = 1 + c * 14, lev = powf(2, 15 - c * 11);
            for (int i = 0; i < BLK; i++) {
                s->crush_ph += 1;
                if (s->crush_ph >= hold) {
                    s->crush_ph -= hold;
                    s->crush_h[0] = roundf(x[i * 2] * lev) / lev;
                    s->crush_h[1] = roundf(x[i * 2 + 1] * lev) / lev;
                }
                x[i * 2] = s->crush_h[0]; x[i * 2 + 1] = s->crush_h[1];
            }
        }
        if (p[S_drive] > 0.01f) {
            float d = 1 + p[S_drive] * p[S_drive] * 40, o = 1 / powf(d, 0.6f);
            for (int i = 0; i < BLK * 2; i++) x[i] = tanhf(x[i] * d) * o;
        }
        if (p[S_phone] > 0.01f)
            for (int i = 0; i < BLK * 2; i++) {
                float w = tanhf(2.5f * bq(&s->ph2, i & 1, bq(&s->ph1, i & 1, x[i]))) * 0.8f;
                x[i] += p[S_phone] * (w - x[i]);
            }
        if (p[S_muff] > 0.01f) for (int i = 0; i < BLK * 2; i++) x[i] = bq(&s->mf2, i & 1, bq(&s->mf1, i & 1, x[i]));
        if (p[S_chorus] > 0.01f)
            for (int i = 0; i < BLK; i++) {
                s->cho[s->cw & 4095][0] = x[i * 2]; s->cho[s->cw & 4095][1] = x[i * 2 + 1];
                s->chph += 2 * PI * 0.8 / SR;
                for (int c = 0; c < 2; c++) {
                    float dl = 900 + 260 * (float)sin(s->chph + c * PI / 2), fr = dl - floorf(dl);
                    uint32_t k = s->cw - (uint32_t)dl;
                    x[i * 2 + c] += p[S_chorus] * 0.8f * (s->cho[k & 4095][c] * (1 - fr) + s->cho[(k - 1) & 4095][c] * fr);
                }
                s->cw++;
            }
    }
    if (p[S_echo_on] > 0.5f) {
        float tt = p[S_echo_t] * SR / 1000;
        if (s->etime < 1) s->etime = tt;
        for (int i = 0; i < BLK; i++) {
            s->etime += 0.0004f * (tt - s->etime); /* gliding the time bends like tape instead of clicking */
            float fr = s->etime - floorf(s->etime);
            uint32_t k = s->ew - (uint32_t)s->etime;
            for (int c = 0; c < 2; c++) {
                float d = s->echo[k & (ESZ - 1)][c] * (1 - fr) + s->echo[(k - 1) & (ESZ - 1)][c] * fr;
                s->echo[s->ew & (ESZ - 1)][c] = x[i * 2 + c] + p[S_echo_fb] * bq(&s->elp, c, d);
                x[i * 2 + c] += p[S_echo_mix] * d;
            }
            s->ew++;
        }
    }
    if (p[S_rev_on] > 0.5f) rev_process(&s->rev, x, p[S_rev_size], p[S_rev_decay], p[S_rev_damp], p[S_rev_mix]);

    if (s->dip == 1 || swap)
        for (int i = 0; i < BLK; i++) {
            float g = swap ? (float)i / BLK : 1 - (float)i / BLK;
            x[i * 2] *= g; x[i * 2 + 1] *= g;
        }
    float chk = 0;
    for (int i = 0; i < BLK * 2; i++) chk += fabsf(x[i]);
    if (!isfinite(chk) || chk > 1e6f) { /* never let a broken filter state reach the ears */
        LONG ver = s->ver;
        memset(s, 0, sizeof *s);
        s->ver = ver - 1; s->ps.ratio = 1;
        memset(x, 0, sizeof(float) * BLK * 2);
    }
}

/* ------------------------------------------------------------------ bus limiter and loudness */
#define LA 96
typedef struct {
    float d[LA][2], mn[LA], bx[LA], g, sum;
    int i, primed, hot, idle;
    float gain;
    Bq k1, k2;
    float ms[150];
    int mi;
    float pk[2], gr;
} Bus;
static Bus BU[NBUS + 1]; /* the last one is output A again, without the private preview */
static void bus_process(Bus *u, int b, float *x) {
    float tgt = BP[b][B_mute] > 0.5f || BP[b][B_gain] <= -59.9f ? 0 : db2lin(BP[b][B_gain]);
    /* nothing has come in for half a second, so the limiter and the loudness meter are at rest: an unused output costs nothing */
    if (!silent(x)) u->idle = 0;
    else if (u->idle < 200) u->idle++;
    else { u->gain = tgt; u->g = 1; return; }
    float g0 = u->gain, g1 = g0 + 0.35f * (tgt - g0), ceilg = db2lin(BP[b][B_ceil]), rel = coef(80), pk[2] = {0, 0};
    int lim = BP[b][B_lim_on] > 0.5f, mono = BP[b][B_mono] > 0.5f;
    if (fabsf(g1 - tgt) < 1e-5f) g1 = tgt;
    u->gain = g1;
    if (!u->primed) { for (int i = 0; i < LA; i++) u->mn[i] = u->bx[i] = 1; u->sum = LA; u->g = 1; u->primed = 1; }
    float ms = 0, mingr = 1;
    for (int i = 0; i < BLK; i++) {
        float g = g0 + (g1 - g0) * i / BLK, l = x[i * 2] * g, r = x[i * 2 + 1] * g;
        if (mono) l = r = 0.5f * (l + r);
        float a = fmaxf(fabsf(l), fabsf(r)), need = lim && a > ceilg ? ceilg / a : 1, m = 1;
        float ol = u->d[u->i][0], or_ = u->d[u->i][1];
        u->d[u->i][0] = l; u->d[u->i][1] = r;
        u->mn[u->i] = need;
        if (need < 1) u->hot = LA;
        if (u->hot) { u->hot--; for (int k = 0; k < LA; k++) if (u->mn[k] < m) m = u->mn[k]; } /* the lookahead window */
        u->g = m < u->g ? m : u->g + rel * (m - u->g);
        u->sum += u->g - u->bx[u->i];
        u->bx[u->i] = u->g;
        u->i = (u->i + 1) % LA;
        float s = u->sum / LA, top = lim ? ceilg : 1.f;
        if (s < mingr) mingr = s;
        l = clampf(ol * s, -top, top); r = clampf(or_ * s, -top, top);
        x[i * 2] = l; x[i * 2 + 1] = r;
        if (fabsf(l) > pk[0]) pk[0] = fabsf(l);
        if (fabsf(r) > pk[1]) pk[1] = fabsf(r);
        float kl = bq(&u->k2, 0, bq(&u->k1, 0, l)), kr = bq(&u->k2, 1, bq(&u->k1, 1, r));
        ms += kl * kl + kr * kr;
    }
    float sum = 0; /* re-sum once per block so that rounding never accumulates */
    for (int k = 0; k < LA; k++) sum += u->bx[k];
    u->sum = sum;
    u->ms[u->mi] = ms / BLK;
    u->mi = (u->mi + 1) % 150;
    for (int c = 0; c < 2; c++) if (pk[c] > u->pk[c]) u->pk[c] = pk[c];
    float gr = -lin2db(mingr);
    if (gr > u->gr) u->gr = gr;
}

/* ------------------------------------------------------------------ sample player */
#define NSMP 1024
#define NVOICE 48
typedef struct { float *d; int n; } Smp;
typedef struct {
    int on, slot, id, start, end, fi, fo, loop, rev, route, rel, relN, rough;
    double pos, step;
    int64_t age;
    float gl, gr;
} Voice;
static Smp SM[NSMP];
static Voice VO[NVOICE];
static int next_id = 1;
static CRITICAL_SECTION cs;

static inline void smp_at(const Smp *s, double pos, float *o) {
    int i = (int)floor(pos);
    float t = (float)(pos - i);
    if (t < 1e-6f) { if (i >= 0 && i < s->n) { o[0] = s->d[i * 2]; o[1] = s->d[i * 2 + 1]; } else o[0] = o[1] = 0; return; }
    int a = i > 0 ? i - 1 : 0, b = i < 0 ? 0 : i, c = i + 1 < s->n ? i + 1 : s->n - 1, d = i + 2 < s->n ? i + 2 : s->n - 1;
    if (b >= s->n) b = s->n - 1;
    for (int k = 0; k < 2; k++) o[k] = herm(s->d[a * 2 + k], s->d[b * 2 + k], s->d[c * 2 + k], s->d[d * 2 + k], t);
}
#define LXF 128
static void voice_render(Voice *v, float *out) {
    const Smp *s = &SM[v->slot];
    for (int i = 0; i < BLK; i++) {
        double left = (v->end - v->pos) / v->step;
        if (left <= 0) {
            if (!v->loop) { v->on = 0; return; }
            v->pos -= (v->end - v->start);
            left = (v->end - v->pos) / v->step;
        }
        float o[2], g = 1;
        smp_at(s, v->rev ? v->start + v->end - 1 - v->pos : v->pos, o);
        if (v->loop && !v->rev && v->start >= LXF && v->end - v->pos < LXF) { /* click-free loop point */
            float q[2], t = (float)((v->end - v->pos) / LXF);
            smp_at(s, v->pos - (v->end - v->start), q);
            o[0] = o[0] * t + q[0] * (1 - t); o[1] = o[1] * t + q[1] * (1 - t);
        }
        if (v->loop && v->rough) { /* the ends do not match: dip for under 3 ms instead of clicking */
            if (left < LXF) g = (float)(left / LXF);
            else if (v->age > LXF && v->pos - v->start < LXF) g = (float)((v->pos - v->start) / LXF);
        }
        if (v->age < v->fi) g *= (float)v->age / v->fi;
        if (!v->loop && left < v->fo) g *= (float)(left / v->fo);
        if (v->rel > 0) {
            g *= (float)v->rel / v->relN;
            if (--v->rel == 0) { v->on = 0; return; }
        }
        out[i * 2] += o[0] * g * v->gl; out[i * 2 + 1] += o[1] * g * v->gr;
        v->pos += v->step; v->age++;
    }
}
API int osp_load(int slot, const float *d, int n) {
    float *nd = NULL, *old;
    if (slot < 0 || slot >= NSMP) return -1;
    if (d && n > 0) {
        nd = malloc(sizeof(float) * 2 * (size_t)n);
        if (!nd) return -2;
        memcpy(nd, d, sizeof(float) * 2 * (size_t)n);
    }
    EnterCriticalSection(&cs);
    for (int i = 0; i < NVOICE; i++) if (VO[i].slot == slot) VO[i].on = 0;
    old = SM[slot].d;
    SM[slot].d = nd; SM[slot].n = nd ? n : 0;
    LeaveCriticalSection(&cs);
    free(old);
    return 0;
}
/* route: 0 = through the pads strip, 1 = private preview, headphones only,
   2-4 = test signal that replaces everything on output A, B or C */
API int osp_play(int slot, int start, int end, int fi, int fo, float gain_db, float pan, float speed, int loop, int rev, int route) {
    int id = -1;
    if (slot < 0 || slot >= NSMP) return -1;
    EnterCriticalSection(&cs);
    if (SM[slot].d) {
        int n = SM[slot].n, k = -1;
        if (start < 0) start = 0;
        if (end <= 0 || end > n) end = n;
        if (start < end - 16) {
            for (int i = 0; i < NVOICE; i++) if (!VO[i].on) { k = i; break; }
            if (k < 0) { k = 0; for (int i = 1; i < NVOICE; i++) if (VO[i].id < VO[k].id) k = i; }
            Voice *v = &VO[k];
            memset(v, 0, sizeof *v);
            float g = db2lin(gain_db);
            v->slot = slot; v->id = id = next_id++;
            v->start = start; v->end = end; v->pos = start;
            v->step = clampf(speed, 0.1f, 8); v->fi = fi; v->fo = fo; v->loop = loop; v->rev = rev; v->route = route;
            v->gl = g * (pan > 0 ? 1 - pan : 1); v->gr = g * (pan < 0 ? 1 + pan : 1);
            const float *q = SM[slot].d;
            v->rough = (rev || start < LXF) && fabsf(q[start * 2] - q[end * 2 - 2]) + fabsf(q[start * 2 + 1] - q[end * 2 - 1]) > 0.02f;
            v->on = 1;
        }
    }
    LeaveCriticalSection(&cs);
    return id;
}
/* id > 0: that voice. id == 0: every voice of the slot, or all voices when slot < 0. */
API int osp_stop(int id, int slot, int fade) {
    int n = 0;
    if (fade < 240) fade = 240; /* 5 ms, so stopping never clicks */
    EnterCriticalSection(&cs);
    for (int i = 0; i < NVOICE; i++) {
        Voice *v = &VO[i];
        if (!v->on || (id > 0 ? v->id != id : slot >= 0 && v->slot != slot)) continue;
        if (!v->rel || v->rel > fade) {
            float cur = v->rel ? (float)v->rel / v->relN : 1;
            v->relN = fade; v->rel = (int)(fade * cur);
            if (v->rel < 1) v->rel = 1;
        }
        n++;
    }
    LeaveCriticalSection(&cs);
    return n;
}
/* fills [slot, id, route, position in frames] per active voice */
API int osp_voices(int *out, int cap) {
    int n = 0;
    EnterCriticalSection(&cs);
    for (int i = 0; i < NVOICE && n < cap; i++)
        if (VO[i].on && !VO[i].rel) {
            Voice *v = &VO[i];
            out[n * 4] = v->slot; out[n * 4 + 1] = v->id; out[n * 4 + 2] = v->route;
            out[n * 4 + 3] = (int)(v->rev ? v->start + v->end - 1 - v->pos : v->pos);
            n++;
        }
    LeaveCriticalSection(&cs);
    return n;
}

/* ------------------------------------------------------------------ capture taps (recorder, replay, mic test) */
#define TAPN (SR * 16)
#define TAPMAX (SR * 331) /* tap 0 can remember up to 5 minutes. Memory is only used up to the length that was asked for. */
static float *tap[2];
static volatile int64_t tap_w[2], tap_lo[2];
static volatile int tap_n[2] = {0, TAPN};
static volatile LONG tap_req = -1, tap_ack;
static CRITICAL_SECTION tcs;
API int64_t osp_tap_pos(int t) { return t < 0 || t > 1 ? 0 : tap_w[t]; }
/* how many frames before now can still be read */
API int osp_tap_have(int t) {
    if (t < 0 || t > 1 || !tap_n[t]) return 0;
    int64_t a = tap_w[t] - tap_lo[t], b = tap_n[t] - SR;
    return (int)(a < b ? a : b);
}
API int osp_tap_read(int t, int64_t from, float *out, int n) {
    if (t < 0 || t > 1 || !tap[t] || from < 0) return -1;
    EnterCriticalSection(&tcs);
    int N = tap_n[t], ok = N && from >= tap_lo[t] && from + n <= tap_w[t] && tap_w[t] - from <= N - SR;
    if (ok) {
        int o = (int)(from % N), a = n < N - o ? n : N - o;
        memcpy(out, tap[t] + o * 2, sizeof(float) * 2 * a);
        memcpy(out + a * 2, tap[t], sizeof(float) * 2 * (n - a));
    }
    LeaveCriticalSection(&tcs);
    return ok ? n : -1;
}
static volatile int run;
static int tap_ask(int n) {
    if (!run) { tap_n[0] = n; tap_lo[0] = tap_w[0]; return 1; }
    tap_ack = 0;
    InterlockedExchange(&tap_req, n);
    for (int i = 0; i < 500 && !tap_ack; i++) Sleep(1);
    return tap_ack;
}
/* Remember this many seconds in tap 0. 0 = remember nothing, and really forget what was there. */
API int osp_tap_keep(int sec) {
    EnterCriticalSection(&tcs);
    int ok = tap_ask(0); /* the audio thread no longer touches the memory after this */
    if (ok) {
        VirtualFree(tap[0], sizeof(float) * 2 * TAPMAX, MEM_DECOMMIT);
        int n = (sec > 300 ? 300 : sec) * SR + SR * 16;
        if (sec > 0) ok = VirtualAlloc(tap[0], sizeof(float) * 2 * n, MEM_COMMIT, PAGE_READWRITE) != NULL && tap_ask(n);
    }
    LeaveCriticalSection(&tcs);
    return ok;
}

/* ------------------------------------------------------------------ devices */
typedef struct { int device, channelCount; unsigned long sampleFormat; double suggestedLatency; void *info; } PaParams;
typedef int PaCb(const void *, void *, unsigned long, const void *, unsigned long, void *);
static int (*pOpen)(void **, const PaParams *, const PaParams *, double, unsigned long, unsigned long, PaCb *, void *);
static int (*pStart)(void *), (*pClose)(void *), (*pAbort)(void *);

#define FSZ 16384
typedef struct {
    float b[FSZ][2];
    volatile uint32_t w, r;
    void *stream;
    volatile int open, primed, ch, cbmax, target, app, tight, hid;
    volatile LONG xruns;
    volatile double last;
    double avg, ratio, nom; /* nom: device rate / 48000 */
    int base, low, calm, patience, gave; /* the smallest store, the least that was left over lately, blocks without trouble, how many it takes to trust it, and whether some was given back */
    Rs rs;
} Dev;
#define HEAR 2 /* speakers that are listened to, so their sound can be taken out of the mic */
static Dev DI[NIN + 1 + HEAR], DO[NBUS];
static HANDLE ev;
static inline uint32_t fill(const Dev *d) { return __atomic_load_n(&d->w, __ATOMIC_ACQUIRE) - __atomic_load_n(&d->r, __ATOMIC_ACQUIRE); }
static int base_target(int n) { return n + n / 2 + 128 + (int)GP[G_safety] * 192; }
#define TRUST (SR / BLK * 60)
static void grow(Dev *d) {
    if (d->target < 4800 * d->nom) d->target += 160;
    if (d->gave && d->patience < TRUST * 64) d->patience *= 2; /* it was given back too early */
    d->gave = d->calm = 0; d->low = 1 << 30;
}
/* A dropout makes the store larger, which means a longer delay. When all is well again it goes back, so the delay does not add up
 * over days. left: what remained in store this time. Only what was never needed in the whole time is given back, and 2 ms less than that. */
static void ease(Dev *d, int left, int n) {
    if (left < d->low) d->low = left;
    if ((d->calm += n) < d->patience) return;
    int spare = d->low - (int)(96 * d->nom), over = d->target - d->base;
    if (spare > over) spare = over;
    if (spare > 0) { d->target -= spare < 160 ? spare : 160; d->gave = 1; }
    d->calm = 0; d->low = 1 << 30;
}

static int cb_in(const void *in, void *out, unsigned long n, const void *t, unsigned long fl, void *u) {
    Dev *d = u;
    const float *x = in;
    uint32_t w = d->w;
    (void)out; (void)t; (void)fl;
    d->last = now_s();
    if ((int)n > d->cbmax) { d->cbmax = (int)n; int t = d->tight ? (int)n + 96 : base_target((int)n); if (d->target < t) d->target = d->base = t; } /* the speakers have to be heard before the mic hears them */
    if (!x || fill(d) + n > FSZ - 8) return 0;
    for (unsigned long i = 0; i < n; i++, w++) {
        d->b[w & (FSZ - 1)][0] = x[i * d->ch];
        d->b[w & (FSZ - 1)][1] = x[i * d->ch + (d->ch > 1)];
    }
    __atomic_store_n(&d->w, w, __ATOMIC_RELEASE);
    return 0;
}
static int cb_out(const void *in, void *out, unsigned long n, const void *t, unsigned long fl, void *u) {
    Dev *d = u;
    float *x = out;
    uint32_t r = d->r, have = fill(d);
    (void)in; (void)t; (void)fl;
    d->last = now_s();
    if ((int)n > d->cbmax) { d->cbmax = (int)n; if (d->target < base_target((int)n)) d->target = d->base = base_target((int)n); }
    if (!d->primed && have >= (uint32_t)d->target) d->primed = 1;
    if (!d->primed || have < n) {
        if (d->primed) { InterlockedIncrement(&d->xruns); grow(d); d->primed = 0; }
        memset(x, 0, sizeof(float) * n * d->ch);
    } else {
        ease(d, (int)(have - n), (int)(n / d->nom) / BLK);
        for (unsigned long i = 0; i < n; i++, r++) {
            const float *f = d->b[r & (FSZ - 1)];
            if (d->ch == 1) x[i] = 0.5f * (f[0] + f[1]);
            else { x[i * d->ch] = f[0]; x[i * d->ch + 1] = f[1]; for (int c = 2; c < d->ch; c++) x[i * d->ch + c] = 0; }
        }
        __atomic_store_n(&d->r, r, __ATOMIC_RELEASE);
    }
    SetEvent(ev);
    return 0;
}

static void drift(Dev *d) {
    double f = fill(d), err;
    d->avg += (f - d->avg) * (BLK / (double)SR) / 0.7;
    err = d->avg - d->target;
    d->ratio = 1 + clampf((float)(err / d->nom * 2.5e-6), -0.004f, 0.004f);
}
static void in_pull(Dev *d, float *x) {
    memset(x, 0, sizeof(float) * BLK * 2);
    if (!d->open) return;
    uint32_t have = fill(d);
    if (!d->primed) {
        if (have < (uint32_t)d->target) return;
        d->primed = 1; d->avg = have;
    }
    if (have > (uint32_t)(d->target * 2 + 2400)) { /* far behind, e.g. after sleep: catch up at once */
        __atomic_store_n(&d->r, d->w - (uint32_t)d->target, __ATOMIC_RELEASE);
        d->avg = d->target; have = (uint32_t)d->target;
    }
    drift(d);
    if (have < BLK * d->nom * 1.01 + 3) {
        d->primed = 0;
        if (d->app && now_s() - d->last > 0.03) return; /* the program simply stopped making sound */
        InterlockedIncrement(&d->xruns); grow(d);
        return;
    }
    ease(d, (int)have - (int)(BLK * d->nom * 1.01 + 3), 1);
    uint32_t r = d->r;
    for (int i = 0; i < BLK; i++) {
        while (d->rs.pos >= 1) { rs_push(&d->rs, d->b[r & (FSZ - 1)]); r++; d->rs.pos -= 1; }
        rs_get(&d->rs, d->rs.pos, &x[i * 2]);
        d->rs.pos += d->ratio * d->nom;
    }
    __atomic_store_n(&d->r, r, __ATOMIC_RELEASE);
}
static void out_push(Dev *d, const float *x, int master) {
    uint32_t w = d->w;
    if (!d->open || fill(d) > FSZ - BLK * 5) return;
    double step = 1;
    if (master) d->avg = d->target; /* this device is the clock, so it never drifts */
    else {
        if (fill(d) > (uint32_t)(d->target * 2 + 2400)) return;
        if (d->primed) { drift(d); step = d->ratio; } else d->avg = d->target;
    }
    step /= d->nom;
    for (int i = 0; i < BLK; i++) {
        rs_push(&d->rs, &x[i * 2]);
        while (d->rs.pos < 1) { rs_get(&d->rs, d->rs.pos, d->b[w & (FSZ - 1)]); w++; d->rs.pos += step; }
        d->rs.pos -= 1;
    }
    __atomic_store_n(&d->w, w, __ATOMIC_RELEASE);
}

/* ------------------------------------------------------------------ sound of one program
 * Windows 10 2004 and later can hand over what one program plays, bit for bit, before it reaches any device. */
typedef struct { int type; DWORD pid; int mode; } LoopParams; /* AUDIOCLIENT_ACTIVATION_PARAMS */
typedef struct { IActivateAudioInterfaceCompletionHandlerVtbl *lpVtbl; volatile LONG ref; HANDLE done; } Waiter;
DEFINE_GUID(IID_Agile, 0x94ea2b94, 0xe9cc, 0x49e0, 0xc0, 0xff, 0xee, 0x64, 0xca, 0x8f, 0x5b, 0x90);
static HRESULT STDMETHODCALLTYPE wt_qi(IActivateAudioInterfaceCompletionHandler *t, REFIID id, void **o) {
    if (IsEqualGUID(id, &IID_IUnknown) || IsEqualGUID(id, &IID_Agile) || IsEqualGUID(id, &IID_IActivateAudioInterfaceCompletionHandler)) {
        *o = t; InterlockedIncrement(&((Waiter *)t)->ref); return S_OK;
    }
    *o = NULL; return E_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE wt_add(IActivateAudioInterfaceCompletionHandler *t) { return (ULONG)InterlockedIncrement(&((Waiter *)t)->ref); }
static ULONG STDMETHODCALLTYPE wt_rel(IActivateAudioInterfaceCompletionHandler *t) {
    LONG n = InterlockedDecrement(&((Waiter *)t)->ref);
    if (!n) { CloseHandle(((Waiter *)t)->done); free(t); }
    return (ULONG)n;
}
static HRESULT STDMETHODCALLTYPE wt_done(IActivateAudioInterfaceCompletionHandler *t, IActivateAudioInterfaceAsyncOperation *op) {
    (void)op; SetEvent(((Waiter *)t)->done); return S_OK;
}
static IActivateAudioInterfaceCompletionHandlerVtbl wt_vt = {wt_qi, wt_add, wt_rel, wt_done};

typedef struct { HANDLE th, up; volatile int stop, err; DWORD pid; int exclude; wchar_t name[256]; } App;
static App AP[NIN + 1 + HEAR];
static IMMDevice *dev_named(IMMDeviceEnumerator *en, int out, const wchar_t *name);
static HRESULT app_client(App *a, IAudioClient **cl) {
    HMODULE m = LoadLibraryA("mmdevapi.dll");
    HRESULT (WINAPI *act)(LPCWSTR, REFIID, PROPVARIANT *, IActivateAudioInterfaceCompletionHandler *, IActivateAudioInterfaceAsyncOperation **) =
        m ? (void *)GetProcAddress(m, "ActivateAudioInterfaceAsync") : NULL;
    if (!act) return E_NOTIMPL;
    LoopParams lp = {1 /* process loopback */, a->pid, a->exclude};
    PROPVARIANT pv;
    memset(&pv, 0, sizeof pv);
    pv.vt = VT_BLOB; pv.blob.cbSize = sizeof lp; pv.blob.pBlobData = (BYTE *)&lp;
    Waiter *w = calloc(1, sizeof *w);
    if (!w) return E_OUTOFMEMORY;
    w->lpVtbl = &wt_vt; w->ref = 1; w->done = CreateEventA(NULL, TRUE, FALSE, NULL);
    IActivateAudioInterfaceAsyncOperation *op = NULL;
    IUnknown *u = NULL;
    HRESULT r2 = E_FAIL, r = act(L"VAD\\Process_Loopback", &IID_IAudioClient, &pv, (IActivateAudioInterfaceCompletionHandler *)w, &op);
    if (SUCCEEDED(r)) {
        if (WaitForSingleObject(w->done, 4000) != WAIT_OBJECT_0) r = HRESULT_FROM_WIN32(ERROR_TIMEOUT);
        else {
            r = IActivateAudioInterfaceAsyncOperation_GetActivateResult(op, &r2, &u);
            if (SUCCEEDED(r)) r = r2;
            if (SUCCEEDED(r)) r = IUnknown_QueryInterface(u, &IID_IAudioClient, (void **)cl);
            if (u) IUnknown_Release(u);
        }
    }
    if (op) IActivateAudioInterfaceAsyncOperation_Release(op);
    wt_rel((IActivateAudioInterfaceCompletionHandler *)w);
    return r;
}
static DWORD WINAPI app_loop(void *u) {
    int idx = (int)(intptr_t)u;
    App *a = &AP[idx];
    Dev *d = &DI[idx];
    IAudioClient *cl = NULL;
    IAudioCaptureClient *cap = NULL;
    HANDLE e = CreateEventA(NULL, FALSE, FALSE, NULL);
    static const float zero[4800 * 2];
    WAVEFORMATEX f = {3 /* float */, 2, SR, SR * 8, 8, 32, 0};
    HRESULT r = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    int com = SUCCEEDED(r);
    IAudioClient *hush = NULL; IAudioRenderClient *rc = NULL; UINT32 room = 0;
    if (a->name[0]) { /* everything that one pair of speakers plays */
        IMMDeviceEnumerator *en = NULL; IMMDevice *dv = NULL;
        r = CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en);
        if (SUCCEEDED(r)) r = (dv = dev_named(en, 1, a->name)) ? IMMDevice_Activate(dv, &IID_IAudioClient, CLSCTX_ALL, NULL, (void **)&cl) : E_FAIL;
        if (SUCCEEDED(r)) r = IAudioClient_Initialize(cl, AUDCLNT_SHAREMODE_SHARED, 0x00020000 | 0x00040000 | 0x80000000 | 0x08000000 /* loopback, events, any format */, 200000, 0, &f, NULL);
        /* silence of our own keeps the sound coming when nothing plays, so the time between speaker and mic stays the same */
        if (SUCCEEDED(r) && SUCCEEDED(IMMDevice_Activate(dv, &IID_IAudioClient, CLSCTX_ALL, NULL, (void **)&hush)) &&
            SUCCEEDED(IAudioClient_Initialize(hush, AUDCLNT_SHAREMODE_SHARED, 0x80000000 | 0x08000000, 2000000, 0, &f, NULL)) && SUCCEEDED(IAudioClient_GetBufferSize(hush, &room)) &&
            SUCCEEDED(IAudioClient_GetService(hush, &IID_IAudioRenderClient, (void **)&rc))) IAudioClient_Start(hush);
        if (dv) IMMDevice_Release(dv);
        if (en) IMMDeviceEnumerator_Release(en);
    } else {
        r = app_client(a, &cl);
        if (SUCCEEDED(r)) r = IAudioClient_Initialize(cl, AUDCLNT_SHAREMODE_SHARED, 0x00020000 | 0x00040000 /* loopback, events */, 200000, 0, &f, NULL);
    }
    if (SUCCEEDED(r)) r = IAudioClient_SetEventHandle(cl, e);
    if (SUCCEEDED(r)) r = IAudioClient_GetService(cl, &IID_IAudioCaptureClient, (void **)&cap);
    if (SUCCEEDED(r)) r = IAudioClient_Start(cl);
    a->err = SUCCEEDED(r) ? 0 : (int)r;
    if (SUCCEEDED(r)) { SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_TIME_CRITICAL); d->open = 1; }
    SetEvent(a->up);
    while (SUCCEEDED(r) && !a->stop) {
        UINT32 n = 0;
        WaitForSingleObject(e, 100);
        if (rc) { UINT32 full = 0; BYTE *b; if (SUCCEEDED(IAudioClient_GetCurrentPadding(hush, &full)) && full < room / 2 && SUCCEEDED(IAudioRenderClient_GetBuffer(rc, room - full, &b))) IAudioRenderClient_ReleaseBuffer(rc, room - full, 2 /* silent */); }
        while (!a->stop && SUCCEEDED(r = IAudioCaptureClient_GetNextPacketSize(cap, &n)) && n) {
            BYTE *b; DWORD fl = 0;
            if (FAILED(r = IAudioCaptureClient_GetBuffer(cap, &b, &n, &fl, NULL, NULL))) break;
            if (fl & AUDCLNT_BUFFERFLAGS_SILENT) { for (UINT32 k = 0; k < n; k += 4800) cb_in(zero, NULL, n - k < 4800 ? n - k : 4800, NULL, 0, d); }
            else cb_in(b, NULL, n, NULL, 0, d);
            r = IAudioCaptureClient_ReleaseBuffer(cap, n);
        }
    }
    d->open = 0;
    if (hush) IAudioClient_Stop(hush);
    if (rc) IAudioRenderClient_Release(rc);
    if (hush) IAudioClient_Release(hush);
    if (cl) IAudioClient_Stop(cl);
    if (cap) IAudioCaptureClient_Release(cap);
    if (cl) IAudioClient_Release(cl);
    CloseHandle(e);
    if (com) CoUninitialize();
    return 0;
}
/* Processes that have a sound session on any output. Fills [pid, active] pairs. */
API int osp_sessions(DWORD *out, int cap) {
    int n = 0, com = SUCCEEDED(CoInitializeEx(NULL, COINIT_MULTITHREADED));
    IMMDeviceEnumerator *en = NULL;
    IMMDeviceCollection *col = NULL;
    UINT nd = 0;
    if (SUCCEEDED(CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en)) &&
        SUCCEEDED(IMMDeviceEnumerator_EnumAudioEndpoints(en, eRender, DEVICE_STATE_ACTIVE, &col))) IMMDeviceCollection_GetCount(col, &nd);
    for (UINT i = 0; i < nd; i++) {
        IMMDevice *dv = NULL; IAudioSessionManager2 *sm = NULL; IAudioSessionEnumerator *se = NULL;
        int ns = 0;
        if (SUCCEEDED(IMMDeviceCollection_Item(col, i, &dv)) && SUCCEEDED(IMMDevice_Activate(dv, &IID_IAudioSessionManager2, CLSCTX_ALL, NULL, (void **)&sm)) &&
            SUCCEEDED(IAudioSessionManager2_GetSessionEnumerator(sm, &se))) IAudioSessionEnumerator_GetCount(se, &ns);
        for (int k = 0; k < ns; k++) {
            IAudioSessionControl *c = NULL; IAudioSessionControl2 *c2 = NULL;
            AudioSessionState st = AudioSessionStateInactive; DWORD pid = 0;
            if (SUCCEEDED(IAudioSessionEnumerator_GetSession(se, k, &c)) && SUCCEEDED(IAudioSessionControl_QueryInterface(c, &IID_IAudioSessionControl2, (void **)&c2)) &&
                SUCCEEDED(IAudioSessionControl2_GetProcessId(c2, &pid)) && pid && SUCCEEDED(IAudioSessionControl2_GetState(c2, &st)) && st != AudioSessionStateExpired && n < cap) {
                out[n * 2] = pid; out[n * 2 + 1] = st == AudioSessionStateActive; n++;
            }
            if (c2) IAudioSessionControl2_Release(c2);
            if (c) IAudioSessionControl_Release(c);
        }
        if (se) IAudioSessionEnumerator_Release(se);
        if (sm) IAudioSessionManager2_Release(sm);
        if (dv) IMMDevice_Release(dv);
    }
    if (col) IMMDeviceCollection_Release(col);
    if (en) IMMDeviceEnumerator_Release(en);
    if (com) CoUninitialize();
    return n;
}

/* ------------------------------------------------------------------ Windows format of a device
 * The same setting as Sound > Properties > Advanced. A cable is only clean when both ends use the same rate. */
typedef struct PolicyConfig PolicyConfig;
typedef struct {
    HRESULT (STDMETHODCALLTYPE *QueryInterface)(PolicyConfig *, REFIID, void **);
    ULONG (STDMETHODCALLTYPE *AddRef)(PolicyConfig *);
    ULONG (STDMETHODCALLTYPE *Release)(PolicyConfig *);
    HRESULT (STDMETHODCALLTYPE *GetMixFormat)(PolicyConfig *, PCWSTR, WAVEFORMATEX **);
    HRESULT (STDMETHODCALLTYPE *GetDeviceFormat)(PolicyConfig *, PCWSTR, INT, WAVEFORMATEX **);
    HRESULT (STDMETHODCALLTYPE *ResetDeviceFormat)(PolicyConfig *, PCWSTR);
    HRESULT (STDMETHODCALLTYPE *SetDeviceFormat)(PolicyConfig *, PCWSTR, WAVEFORMATEX *, WAVEFORMATEX *);
    void *period[2], *share[2];
    HRESULT (STDMETHODCALLTYPE *GetPropertyValue)(PolicyConfig *, PCWSTR, INT, const PROPERTYKEY *, PROPVARIANT *);
    HRESULT (STDMETHODCALLTYPE *SetPropertyValue)(PolicyConfig *, PCWSTR, INT, const PROPERTYKEY *, PROPVARIANT *);
} PolicyVtbl;
struct PolicyConfig { const PolicyVtbl *v; };
DEFINE_GUID(CLSID_Policy, 0x870af99c, 0x171d, 0x4f9e, 0xaf, 0x0d, 0xe6, 0x3d, 0xf4, 0x0c, 0x2b, 0xc9);
DEFINE_GUID(IID_Policy, 0xf8679f50, 0x850a, 0x41cf, 0x9c, 0x72, 0x43, 0x0f, 0x29, 0x02, 0x90, 0xc8);
static const PROPERTYKEY KEY_NAME = {{0xa45c254e, 0xdf1c, 0x4efd, {0x80, 0x20, 0x67, 0xd1, 0x46, 0xa8, 0x50, 0xe0}}, 14};
static const PROPERTYKEY KEY_DESC = {{0xa45c254e, 0xdf1c, 0x4efd, {0x80, 0x20, 0x67, 0xd1, 0x46, 0xa8, 0x50, 0xe0}}, 2};
static const GUID SUB_PCM = {1, 0, 0x10, {0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71}}, SUB_FLOAT = {3, 0, 0x10, {0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71}};
static IMMDevice *dev_named(IMMDeviceEnumerator *en, int out, const wchar_t *name) {
    IMMDeviceCollection *col = NULL;
    IMMDevice *hit = NULL;
    UINT n = 0;
    if (FAILED(IMMDeviceEnumerator_EnumAudioEndpoints(en, out ? eRender : eCapture, DEVICE_STATE_ACTIVE, &col))) return NULL;
    IMMDeviceCollection_GetCount(col, &n);
    for (UINT i = 0; i < n && !hit; i++) {
        IMMDevice *d = NULL; IPropertyStore *ps = NULL; PROPVARIANT v;
        PropVariantInit(&v);
        if (SUCCEEDED(IMMDeviceCollection_Item(col, i, &d)) && SUCCEEDED(IMMDevice_OpenPropertyStore(d, STGM_READ, &ps)) &&
            SUCCEEDED(IPropertyStore_GetValue(ps, &KEY_NAME, &v)) && v.vt == VT_LPWSTR && !wcscmp(v.pwszVal, name)) { hit = d; d = NULL; }
        PropVariantClear(&v);
        if (ps) IPropertyStore_Release(ps);
        if (d) IMMDevice_Release(d);
    }
    IMMDeviceCollection_Release(col);
    return hit;
}
static void make_format(WAVEFORMATEXTENSIBLE *f, int ch, int rate, int bits, int box, const GUID *sub) {
    memset(f, 0, sizeof *f);
    f->Format.wFormatTag = WAVE_FORMAT_EXTENSIBLE; f->Format.nChannels = (WORD)ch; f->Format.nSamplesPerSec = (DWORD)rate;
    f->Format.wBitsPerSample = (WORD)box; f->Format.nBlockAlign = (WORD)(ch * box / 8); f->Format.nAvgBytesPerSec = (DWORD)(rate * ch * box / 8);
    f->Format.cbSize = 22; f->Samples.wValidBitsPerSample = (WORD)bits; f->dwChannelMask = ch == 1 ? 4 : ch == 2 ? 3 : 0; f->SubFormat = *sub;
}
/* got = [rate, bits, channels]. set_rate = 0 only reads. Returns 0 when it worked. */
API int osp_format(int out, const wchar_t *name, int set_rate, int set_bits, int *got) {
    HRESULT r = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    int com = SUCCEEDED(r);
    IMMDeviceEnumerator *en = NULL; IMMDevice *d = NULL; PolicyConfig *pc = NULL; IAudioClient *cl = NULL;
    LPWSTR id = NULL; WAVEFORMATEX *f = NULL;
    r = CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en);
    if (SUCCEEDED(r)) { d = dev_named(en, out, name); r = d ? IMMDevice_GetId(d, &id) : E_INVALIDARG; }
    if (SUCCEEDED(r)) r = CoCreateInstance(&CLSID_Policy, NULL, CLSCTX_ALL, &IID_Policy, (void **)&pc);
    if (SUCCEEDED(r)) r = pc->v->GetDeviceFormat(pc, id, 0, &f);
    if (SUCCEEDED(r) && set_rate) {
        int ch = f->nChannels, box[2] = {set_bits, 32}, ok = 0;
        WAVEFORMATEXTENSIBLE a, m;
        make_format(&m, ch, set_rate, 32, 32, &SUB_FLOAT);
        r = IMMDevice_Activate(d, &IID_IAudioClient, CLSCTX_ALL, NULL, (void **)&cl);
        for (int i = 0; i < 2 && SUCCEEDED(r) && !ok; i++) {
            make_format(&a, ch, set_rate, set_bits, box[i], &SUB_PCM);
            if (IAudioClient_IsFormatSupported(cl, AUDCLNT_SHAREMODE_EXCLUSIVE, &a.Format, NULL) == S_OK) ok = 1;
        }
        if (SUCCEEDED(r)) r = ok ? pc->v->SetDeviceFormat(pc, id, &a.Format, &m.Format) : AUDCLNT_E_UNSUPPORTED_FORMAT;
        if (SUCCEEDED(r)) { CoTaskMemFree(f); f = NULL; r = pc->v->GetDeviceFormat(pc, id, 0, &f); }
    }
    if (f) {
        got[0] = (int)f->nSamplesPerSec; got[2] = f->nChannels;
        got[1] = f->wFormatTag == WAVE_FORMAT_EXTENSIBLE && ((WAVEFORMATEXTENSIBLE *)f)->Samples.wValidBitsPerSample ? ((WAVEFORMATEXTENSIBLE *)f)->Samples.wValidBitsPerSample : f->wBitsPerSample;
        CoTaskMemFree(f);
    }
    if (cl) IAudioClient_Release(cl);
    if (pc) pc->v->Release(pc);
    if (id) CoTaskMemFree(id);
    if (d) IMMDevice_Release(d);
    if (en) IMMDeviceEnumerator_Release(en);
    if (com) CoUninitialize();
    return SUCCEEDED(r) ? 0 : (int)r;
}

/* The part of a device name that Windows lets people change. to = NULL only reads. Returns 0 when it worked. */
static volatile LONG renamed;
API int osp_rename(int out, const wchar_t *name, const wchar_t *to, wchar_t *got, int cap) {
    HRESULT r = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    int com = SUCCEEDED(r);
    IMMDeviceEnumerator *en = NULL; IMMDevice *d = NULL; PolicyConfig *pc = NULL; LPWSTR id = NULL;
    PROPVARIANT v;
    memset(&v, 0, sizeof v);
    r = CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en);
    if (SUCCEEDED(r)) { d = dev_named(en, out, name); r = d ? IMMDevice_GetId(d, &id) : E_INVALIDARG; }
    if (SUCCEEDED(r)) r = CoCreateInstance(&CLSID_Policy, NULL, CLSCTX_ALL, &IID_Policy, (void **)&pc);
    if (SUCCEEDED(r) && to) {
        v.vt = VT_LPWSTR; v.pwszVal = (LPWSTR)to;
        r = pc->v->SetPropertyValue(pc, id, 0, &KEY_DESC, &v); InterlockedIncrement(&renamed);
        memset(&v, 0, sizeof v);
    }
    if (SUCCEEDED(r)) r = pc->v->GetPropertyValue(pc, id, 0, &KEY_DESC, &v);
    if (SUCCEEDED(r)) {
        if (v.vt == VT_LPWSTR && cap > 0) { wcsncpy(got, v.pwszVal, (size_t)cap - 1); got[cap - 1] = 0; } else r = E_FAIL;
        if (SUCCEEDED(r) && to && wcscmp(got, to)) r = E_ACCESSDENIED;
        PropVariantClear(&v);
    }
    if (pc) pc->v->Release(pc);
    if (id) CoTaskMemFree(id);
    if (d) IMMDevice_Release(d);
    if (en) IMMDeviceEnumerator_Release(en);
    if (com) CoUninitialize();
    return SUCCEEDED(r) ? 0 : (int)r;
}
/* The device Windows plays to or records from by default. Empty when there is none. */
static HRESULT STDMETHODCALLTYPE nt_qi(IMMNotificationClient *t, REFIID id, void **o) {
    *o = IsEqualGUID(id, &IID_IUnknown) || IsEqualGUID(id, &IID_IMMNotificationClient) ? t : NULL;
    return *o ? S_OK : E_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE nt_ref(IMMNotificationClient *t) { (void)t; return 1; } /* it is never freed */
static HRESULT STDMETHODCALLTYPE nt_state(IMMNotificationClient *t, LPCWSTR id, DWORD s) { (void)t; (void)id; (void)s; InterlockedIncrement(&renamed); return S_OK; }
static HRESULT STDMETHODCALLTYPE nt_any(IMMNotificationClient *t, LPCWSTR id) { (void)t; (void)id; InterlockedIncrement(&renamed); return S_OK; }
static HRESULT STDMETHODCALLTYPE nt_def(IMMNotificationClient *t, EDataFlow f, ERole r, LPCWSTR id) { (void)t; (void)f; (void)r; (void)id; InterlockedIncrement(&renamed); return S_OK; }
static HRESULT STDMETHODCALLTYPE nt_prop(IMMNotificationClient *t, LPCWSTR id, const PROPERTYKEY k) { (void)t; (void)id; (void)k; return S_OK; }
static IMMNotificationClientVtbl nt_vt = {nt_qi, nt_ref, nt_ref, nt_state, nt_any, nt_any, nt_def, nt_prop};
static IMMNotificationClient nt = {&nt_vt};
API int osp_default(int out, wchar_t *got, int cap) {
    /* asked all the time, and Windows is slow to answer. So Windows says when something changes, and every half minute it is asked anyway. */
    static __thread IMMDeviceEnumerator *en; static __thread struct { wchar_t name[256]; LONG at; double when; } known[2];
    static __thread int told;
    int com = SUCCEEDED(CoInitializeEx(NULL, COINIT_MULTITHREADED));
    IMMDevice *d = NULL; IPropertyStore *ps = NULL; PROPVARIANT v; LONG at = renamed + 1;
    HRESULT r = S_OK;
    memset(&v, 0, sizeof v);
    got[0] = 0; out = out != 0;
    if (told && known[out].at == at && now_s() - known[out].when < 30) {
        wcsncpy(got, known[out].name, (size_t)cap - 1); got[cap - 1] = 0;
        if (com) CoUninitialize();
        return 0;
    }
    if (!en) {
        r = CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en);
        if (SUCCEEDED(r)) { com = 0; /* COM stays, it belongs to this object */ told = SUCCEEDED(IMMDeviceEnumerator_RegisterEndpointNotificationCallback(en, &nt)); }
    }
    if (SUCCEEDED(r)) r = IMMDeviceEnumerator_GetDefaultAudioEndpoint(en, out ? eRender : eCapture, eConsole, &d);
    if (SUCCEEDED(r)) r = IMMDevice_OpenPropertyStore(d, STGM_READ, &ps);
    if (SUCCEEDED(r)) r = IPropertyStore_GetValue(ps, &KEY_NAME, &v);
    if (SUCCEEDED(r) && v.vt == VT_LPWSTR && cap > 0) { wcsncpy(got, v.pwszVal, (size_t)cap - 1); got[cap - 1] = 0;
        known[out].at = 0;
        if (wcslen(got) < 256) { wcscpy(known[out].name, got); known[out].at = at; known[out].when = now_s(); }
    }
    PropVariantClear(&v);
    if (ps) IPropertyStore_Release(ps);
    if (d) IMMDevice_Release(d);
    if (com) CoUninitialize();
    return SUCCEEDED(r) ? 0 : (int)r;
}
/* Which other programs use this device right now. Returns how many, and fills their process ids. */
API int osp_users(int out, const wchar_t *name, DWORD *pids, int cap) {
    int n = 0, ns = 0, com = SUCCEEDED(CoInitializeEx(NULL, COINIT_MULTITHREADED));
    IMMDeviceEnumerator *en = NULL; IMMDevice *d = NULL; IAudioSessionManager2 *sm = NULL; IAudioSessionEnumerator *se = NULL;
    if (SUCCEEDED(CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en)) && (d = dev_named(en, out, name)) &&
        SUCCEEDED(IMMDevice_Activate(d, &IID_IAudioSessionManager2, CLSCTX_ALL, NULL, (void **)&sm)) &&
        SUCCEEDED(IAudioSessionManager2_GetSessionEnumerator(sm, &se))) IAudioSessionEnumerator_GetCount(se, &ns);
    for (int k = 0; k < ns; k++) {
        IAudioSessionControl *c = NULL; IAudioSessionControl2 *c2 = NULL;
        AudioSessionState st = AudioSessionStateInactive; DWORD pid = 0;
        if (SUCCEEDED(IAudioSessionEnumerator_GetSession(se, k, &c)) && SUCCEEDED(IAudioSessionControl_QueryInterface(c, &IID_IAudioSessionControl2, (void **)&c2)) &&
            SUCCEEDED(IAudioSessionControl2_GetProcessId(c2, &pid)) && pid && pid != GetCurrentProcessId() &&
            SUCCEEDED(IAudioSessionControl2_GetState(c2, &st)) && st == AudioSessionStateActive) { if (n < cap) pids[n] = pid; n++; }
        if (c2) IAudioSessionControl2_Release(c2);
        if (c) IAudioSessionControl_Release(c);
    }
    if (se) IAudioSessionEnumerator_Release(se);
    if (sm) IAudioSessionManager2_Release(sm);
    if (d) IMMDevice_Release(d);
    if (en) IMMDeviceEnumerator_Release(en);
    if (com) CoUninitialize();
    return n;
}
/* Windows volume of a device in percent, or -1. */
API int osp_volume(int out, const wchar_t *name, int *muted) {
    int com = SUCCEEDED(CoInitializeEx(NULL, COINIT_MULTITHREADED)), v = -1;
    IMMDeviceEnumerator *en = NULL; IMMDevice *d = NULL; IAudioEndpointVolume *ev = NULL;
    float f = 0; BOOL m = FALSE;
    if (SUCCEEDED(CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en)) && (d = dev_named(en, out, name)) &&
        SUCCEEDED(IMMDevice_Activate(d, &IID_IAudioEndpointVolume, CLSCTX_ALL, NULL, (void **)&ev)) &&
        SUCCEEDED(IAudioEndpointVolume_GetMasterVolumeLevelScalar(ev, &f)) && SUCCEEDED(IAudioEndpointVolume_GetMute(ev, &m))) { v = (int)(f * 100 + .5f); *muted = m; }
    if (ev) IAudioEndpointVolume_Release(ev);
    if (d) IMMDevice_Release(d);
    if (en) IMMDeviceEnumerator_Release(en);
    if (com) CoUninitialize();
    return v;
}

/* PortAudio probes every raw driver (WDM-KS) when it starts. OSP never uses those, and one driver that does not answer
 * would freeze all sound. So PortAudio is shown an empty driver list and may not open drivers. Call before it starts. */
typedef void *(WINAPI *MakeList)(const GUID *, HWND);
static MakeList make_list;
static volatile LONG kept_out;
static void *WINAPI no_drivers(const GUID *g, PCWSTR e, HWND w, DWORD f) { (void)g; (void)e; (void)f; InterlockedIncrement(&kept_out); return make_list(NULL, w); }
static HANDLE WINAPI files_only(LPCWSTR n, DWORD a, DWORD s, LPSECURITY_ATTRIBUTES sa, DWORD c, DWORD f, HANDLE t) {
    if (n && !wcsncmp(n, L"\\\\?\\", 4)) { InterlockedIncrement(&kept_out); SetLastError(ERROR_ACCESS_DENIED); return INVALID_HANDLE_VALUE; }
    return CreateFileW(n, a, s, sa, c, f, t);
}
API int osp_guard(const wchar_t *lib) {
    HMODULE m = LoadLibraryW(lib), su = LoadLibraryA("setupapi.dll");
    if (!m || !su || !(make_list = (MakeList)(void *)GetProcAddress(su, "SetupDiCreateDeviceInfoList"))) return -1;
    BYTE *b = (BYTE *)m;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(b + ((IMAGE_DOS_HEADER *)b)->e_lfanew);
    IMAGE_DATA_DIRECTORY *dir = &nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    int done = 0;
    if (!dir->VirtualAddress) return -1;
    for (IMAGE_IMPORT_DESCRIPTOR *im = (void *)(b + dir->VirtualAddress); im->Name; im++) {
        if (!im->OriginalFirstThunk) continue;
        IMAGE_THUNK_DATA *nm = (void *)(b + im->OriginalFirstThunk), *at = (void *)(b + im->FirstThunk);
        for (; nm->u1.AddressOfData; nm++, at++) {
            if (IMAGE_SNAP_BY_ORDINAL(nm->u1.Ordinal)) continue;
            const char *fn = (const char *)((IMAGE_IMPORT_BY_NAME *)(b + nm->u1.AddressOfData))->Name;
            void *to = !strcmp(fn, "SetupDiGetClassDevsW") ? (void *)no_drivers : !strcmp(fn, "CreateFileW") ? (void *)files_only : NULL;
            DWORD old;
            if (!to || !VirtualProtect(&at->u1.Function, sizeof(void *), PAGE_READWRITE, &old)) continue;
            at->u1.Function = (ULONGLONG)(uintptr_t)to; done++;
            VirtualProtect(&at->u1.Function, sizeof(void *), old, &old);
        }
    }
    return done;
}
API int osp_kept_out(void) { return kept_out; }

API int osp_close(int out, int idx) {
    if (idx < 0 || idx >= (out ? NBUS : NIN + 1 + HEAR)) return -1;
    Dev *d = out ? &DO[idx] : &DI[idx];
    if (!out && AP[idx].th) {
        AP[idx].stop = 1;
        WaitForSingleObject(AP[idx].th, 6000);
        CloseHandle(AP[idx].th); CloseHandle(AP[idx].up);
        AP[idx].th = NULL; d->app = d->tight = 0;
        return 0;
    }
    if (!d->stream) return 0;
    d->open = 0;
    pAbort(d->stream);
    pClose(d->stream);
    d->stream = NULL;
    return 0;
}
static void dev_reset(Dev *d, int ch, double rate) {
    d->w = d->r = 0; d->primed = 0; d->xruns = 0; d->ch = ch; d->cbmax = 0; d->ratio = 1; d->avg = 0; d->app = 0;
    d->nom = rate / SR;
    d->target = d->base = base_target((int)(rate / 100));
    d->calm = d->gave = 0; d->low = 1 << 30; d->patience = TRUST;
    memset(&d->rs, 0, sizeof d->rs);
    d->last = now_s();
}
/* exclude = 0: this program and its children. exclude = 1: everything except them. */
API int osp_open_app(int idx, DWORD pid, int exclude) {
    if (idx < 0 || idx >= NIN) return -1;
    osp_close(0, idx);
    Sleep(5);
    dev_reset(&DI[idx], 2, SR);
    DI[idx].app = 1;
    DI[idx].base = DI[idx].target += 800; /* nobody plays an instrument through this, so rather 17 ms later than one click */
    AP[idx].stop = 0; AP[idx].err = E_FAIL; AP[idx].pid = pid; AP[idx].exclude = exclude; AP[idx].name[0] = 0;
    AP[idx].up = CreateEventA(NULL, TRUE, FALSE, NULL);
    AP[idx].th = CreateThread(NULL, 0, app_loop, (void *)(intptr_t)idx, 0, NULL);
    WaitForSingleObject(AP[idx].up, 6000);
    int e = AP[idx].err;
    if (e) osp_close(0, idx);
    return e;
}
/* Sharing the screen in Discord records everything that this computer plays, no matter on which device. So a call would get
 * the cable twice: as the microphone, and inside the shared sound. Windows can leave a stream out of such recordings, but
 * PortAudio has no switch for it, so the flag is added while it opens one. The speakers themselves can still be listened to. */
typedef HRESULT (STDMETHODCALLTYPE *InitFn)(IAudioClient *, AUDCLNT_SHAREMODE, DWORD, REFERENCE_TIME, REFERENCE_TIME, const WAVEFORMATEX *, LPCGUID);
static InitFn init0;
static volatile int leave_out, left_out;
static int private_[NBUS];
static HRESULT STDMETHODCALLTYPE init_out(IAudioClient *c, AUDCLNT_SHAREMODE m, DWORD fl, REFERENCE_TIME a, REFERENCE_TIME b, const WAVEFORMATEX *f, LPCGUID g) {
    if (leave_out && m == AUDCLNT_SHAREMODE_SHARED && !(fl & 0x00020000 /* loopback */)) {
        HRESULT r = init0(c, m, fl | 0x01000000 /* AUDCLNT_STREAMFLAGS_PREVENT_LOOPBACK_CAPTURE */, a, b, f, g);
        if (SUCCEEDED(r)) { left_out = 1; return r; }
    }
    return init0(c, m, fl, a, b, f, g); /* a Windows that does not know it */
}
static void patch_init(void) {
    static const IID *const ids[] = {&IID_IAudioClient, &IID_IAudioClient2, &IID_IAudioClient3}; /* one object, but each could have its own table */
    IMMDeviceEnumerator *en = NULL; IMMDeviceCollection *col = NULL; IMMDevice *dv = NULL;
    int com = SUCCEEDED(CoInitializeEx(NULL, COINIT_MULTITHREADED));
    if (SUCCEEDED(CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en)) &&
        SUCCEEDED(IMMDeviceEnumerator_EnumAudioEndpoints(en, eRender, DEVICE_STATE_ACTIVE, &col)) && SUCCEEDED(IMMDeviceCollection_Item(col, 0, &dv)))
        for (int i = 0; i < 3; i++) {
            IAudioClient *c = NULL; DWORD old;
            if (FAILED(IMMDevice_Activate(dv, ids[i], CLSCTX_ALL, NULL, (void **)&c)) || !c) continue;
            void **at = (void **)(void *)&c->lpVtbl->Initialize;
            if (*at != (void *)init_out && (!init0 || *at == (void *)init0) && VirtualProtect(at, sizeof *at, PAGE_READWRITE, &old)) {
                init0 = (InitFn)*at;
                InterlockedExchangePointer(at, (void *)init_out);
                VirtualProtect(at, sizeof *at, old, &old);
            }
            IAudioClient_Release(c);
        }
    if (dv) IMMDevice_Release(dv);
    if (col) IMMDeviceCollection_Release(col);
    if (en) IMMDeviceEnumerator_Release(en);
    if (com) CoUninitialize();
}
/* From the next time it opens: 1 = nobody finds this output in a screen share. */
API void osp_private(int bus, int on) { if (bus >= 0 && bus < NBUS) private_[bus] = on != 0; }
API int osp_open(int out, int idx, int device, int ch, double rate, double latency, void *hostinfo) {
    if (idx < 0 || idx >= (out ? NBUS : NIN + 1) || !pOpen || rate < 8000 || rate > 192000) return -1;
    Dev *d = out ? &DO[idx] : &DI[idx];
    osp_close(out, idx);
    Sleep(5); /* the render thread may still be inside a block that saw this device as open */
    PaParams p = {device, ch, 1 /* float32 */, latency, hostinfo};
    dev_reset(d, ch, rate);
    if (!out) d->base = d->target += 160; /* where nearly every microphone ends up after its first dropout */
    if (!out && idx == PROBE) d->base = d->target += (int)(rate / 25); /* measuring must not add gaps of its own */
    leave_out = out && private_[idx]; left_out = 0;
    if (leave_out) patch_init();
    int e = pOpen(&d->stream, out ? NULL : &p, out ? &p : NULL, rate, 0, 1 /* no extra clipping */, out ? cb_out : cb_in, d);
    d->hid = leave_out && left_out;
    leave_out = 0;
    if (e) { d->stream = NULL; return e; }
    d->open = 1;
    e = pStart(d->stream);
    if (e) { d->open = 0; pClose(d->stream); d->stream = NULL; }
    return e;
}
/* For tests: a device on a made-up clock. It is up to `late` ms late now and then, until `until` seconds. out: [store at first, largest, last, dropouts after that time] in frames */
API void osp_test_store(int out, double sec, double until, double late, double *o) {
    static Dev d; static float x[960];
    float y[BLK * 2] = {0}; double next = 0, t = 0; int k = 0; LONG bad = 0;
    dev_reset(&d, 2, SR); d.open = 1; d.base = d.target += out ? 0 : 160;
    o[0] = o[1] = d.target;
    for (; t < sec; t += (double)BLK / SR) {
        int held = t < until && fmod(t, 7) < late * 1e-3; /* every 7 s one side stands still for a moment */
        if (!out) { while (next <= t && !held) { cb_in(x, NULL, 480, NULL, 0, &d); next += .01; } in_pull(&d, y); }
        else {
            for (int i = 0; i < 8 && !held && (int)fill(&d) < d.target + BLK; i++) out_push(&d, y, 1);
            while (next <= t) { cb_out(NULL, x, 480, NULL, 0, &d); next += .01; }
        }
        if (d.target > o[1]) o[1] = d.target;
        if (!k && t >= until) { k = 1; bad = d.xruns; }
    }
    o[2] = d.target; o[3] = d.xruns - bad;
}
API int osp_hidden(int bus) { return bus >= 0 && bus < NBUS && DO[bus].stream && DO[bus].hid; }
/* [open, seconds since last callback, dropouts, latency in ms] */
API void osp_dev_stat(int out, int idx, double *o) {
    Dev *d = out ? &DO[idx] : &DI[idx];
    o[0] = d->open; o[1] = now_s() - d->last; o[2] = d->xruns;
    o[3] = d->nom > 0 ? (d->target + d->cbmax * 0.5) * 1000.0 / (SR * d->nom) : 0;
}

/* ------------------------------------------------------------------ render */
static volatile float mic_env;
static volatile float cpu_load;
/* An output can be a source again: this input takes the finished mix of that output, one block later. */
static volatile LONG FEED[NIN]; /* output + 1, 0 = off */

#define NAP 450 /* blocks, 1.2 s */
static void render(const float *tin, float *tout) {
    static float x[NSTRIP][BLK * 2], raw[BLK * 2], post[NSTRIP][BLK * 2], bus[NBUS][BLK * 2], prev[BLK * 2], inj[NBUS][BLK * 2], probe[BLK * 2], ret[NBUS][BLK * 2];
    int solo = 0, master = -1;
    double t = now_s();
    for (int c = 0; c < NIN; c++) {
        int fd = FEED[c];
        if (fd) memcpy(x[IN_STRIP[c]], ret[fd - 1], sizeof x[0]);
        else if (tin) memcpy(x[IN_STRIP[c]], tin + c * BLK * 2, sizeof x[0]);
        else in_pull(&DI[c], x[IN_STRIP[c]]);
    }
    in_pull(&DI[PROBE], probe);
    if (!tin) {
        memset(spk, 0, sizeof spk);
        for (int k = NIN + 1; k < NIN + 1 + HEAR; k++) if (DI[k].open) { float q[BLK * 2]; in_pull(&DI[k], q); for (int i = 0; i < BLK; i++) spk[i] += 0.5f * (q[i * 2] + q[i * 2 + 1]); }
    }
    int tst[NBUS] = {0};
    memset(inj, 0, sizeof inj);
    memcpy(raw, x[0], sizeof raw);
    memset(x[2], 0, sizeof x[2]);
    memset(prev, 0, sizeof prev);
    EnterCriticalSection(&cs);
    for (int i = 0; i < NVOICE; i++) if (VO[i].on) {
        int t = VO[i].route - 2;
        if (t >= 0 && t < NBUS) tst[t] = 1;
        voice_render(&VO[i], t >= 0 && t < NBUS ? inj[t] : VO[i].route == 1 ? prev : x[2]);
    }
    LeaveCriticalSection(&cs);

    memset(bus, 0, sizeof bus);
    for (int s = 0; s < NSTRIP; s++) if (SP[s][S_solo] > 0.5f) solo = 1;
    uint32_t sw = scope_w;
    for (int s = 0; s < NSTRIP; s++) {
        Strip *q = &ST[s];
        /* A source without sound sleeps once its echoes have died away. The longest pause between two echoes is one second. */
        int zero = silent(x[s]);
        if (!zero) q->idle = 0;
        else if (q->idle >= NAP && q->ver == strip_ver[s]) {
            if (q->idle++ == NAP) memset(post[s], 0, sizeof post[s]);
            if (q->idle < NAP + 40) for (int i = 0; i < BLK; i++) scope[s][(sw + i) & 4095] = 0;
            if (q->idle > NAP + 1000) q->idle = NAP + 100;
            if (s == 0) mic_env *= 0.985f;
            q->duckg = 1;
            continue;
        }
        strip_process(s, x[s]);
        if (zero) {
            float top = 0;
            for (int i = 0; i < BLK * 2; i++) top = fmaxf(top, fabsf(x[s][i]));
            q->idle = top < 1e-6f ? q->idle < NAP ? q->idle + 1 : NAP : 0;
        }
        if (s == 0) {
            float e = 0;
            for (int i = 0; i < BLK * 2; i++) if (fabsf(x[0][i]) > e) e = fabsf(x[0][i]);
            if (SP[0][S_mute] > 0.5f) e = 0;
            mic_env = e > mic_env ? e : mic_env * 0.985f;
        }
        float dt = s && mic_env > 0.012f ? db2lin(-SP[s][S_duck]) : 1;
        q->duckg += (dt < q->duckg ? 0.08f : 0.008f) * (dt - q->duckg);
        float g = SP[s][S_mute] > 0.5f || (solo && SP[s][S_solo] < 0.5f) || SP[s][S_gain] <= -59.9f ? 0 : db2lin(SP[s][S_gain]) * q->duckg;
        float pan = SP[s][S_pan], gg[2] = {g * (pan > 0 ? 1 - pan : 1), g * (pan < 0 ? 1 + pan : 1)};
        /* post-fader signal, for the meter and the recorder */
        static float pg[NSTRIP][2];
        for (int c = 0; c < 2; c++) {
            float a = pg[s][c], b = a + 0.35f * (gg[c] - a);
            if (fabsf(b - gg[c]) < 1e-5f) b = gg[c];
            pg[s][c] = b;
            for (int i = 0; i < BLK; i++) {
                float y = x[s][i * 2 + c] * (a + (b - a) * i / BLK);
                post[s][i * 2 + c] = y;
                if (fabsf(y) > q->pk[c]) q->pk[c] = fabsf(y);
            }
        }
        for (int b = 0; b < NBUS; b++) {
            float a = q->g[b][0], z = a + 0.35f * (SP[s][S_routeA + b] - a);
            if (z < 1e-5f) z = 0;
            if (fabsf(z - SP[s][S_routeA + b]) < 1e-5f) z = SP[s][S_routeA + b];
            q->g[b][0] = z;
            if (a > 0 || z > 0) for (int i = 0; i < BLK * 2; i++) bus[b][i] += post[s][i] * (a + (z - a) * (i >> 1) / BLK);
        }
        for (int i = 0; i < BLK; i++) scope[s][(sw + i) & 4095] = 0.5f * (x[s][i * 2] + x[s][i * 2 + 1]);
    }
    for (int c = 0; c < NIN; c++) if (FEED[c] == 1) { /* the preview is only for your own ears, so it must not travel on */
        memcpy(ret[0], bus[0], sizeof ret[0]);
        bus_process(&BU[NBUS], 0, ret[0]);
        break;
    }
    float pvg = db2lin(GP[G_preview]);
    for (int i = 0; i < BLK * 2; i++) bus[0][i] += prev[i] * pvg;

    double tn = now_s();
    for (int b = 0; b < NBUS && master < 0; b++) if (DO[b].open && tn - DO[b].last < 0.25) master = b;
    for (int b = 0; b < NBUS; b++) {
        bus_process(&BU[b], b, bus[b]);
        if (b) memcpy(ret[b], bus[b], sizeof ret[b]);
        if (tst[b]) {
            memcpy(bus[b], inj[b], sizeof bus[b]);
            for (int i = 0; i < BLK * 2; i++) if (fabsf(bus[b][i]) > BU[b].pk[i & 1]) BU[b].pk[i & 1] = fabsf(bus[b][i]);
        }
        for (int i = 0; i < BLK; i++) scope[NSTRIP + b][(sw + i) & 4095] = 0.5f * (bus[b][i * 2] + bus[b][i * 2 + 1]);
        if (!tin) out_push(&DO[b], bus[b], b == master);
        if (tout) memcpy(tout + b * BLK * 2, bus[b], sizeof bus[b]);
    }
    scope_w = sw + BLK;

    /* tap sources: 0 headphones, 1 stream, 2 aux, 3 mic (processed), 4 mic (raw), 5 extra 1, 6 pads, 7 cable probe, 8-14 extra 2-8, 15 recording, 16-18 outputs D-F */
    for (int k = 0; k < 2; k++) {
        int src = (int)GP[k ? G_tap1 : G_tap0];
        const float *f = src < 3 ? bus[src] : src == 3 ? post[0] : src == 4 ? raw : src == 7 ? probe : src < 15 ? post[src < 7 ? src - 4 : src - 5] : bus[src == 15 ? REC : src - 13];
        int64_t w = tap_w[k];
        float *o = tap[k];
        LONG rq = k ? -1 : InterlockedExchange(&tap_req, -1);
        if (rq >= 0) { tap_n[0] = rq; tap_lo[0] = w; InterlockedExchange(&tap_ack, 1); }
        int N = tap_n[k];
        if (!N) w += BLK;
        else for (int i = 0; i < BLK; i++, w++) { o[(w % N) * 2] = f[i * 2]; o[(w % N) * 2 + 1] = f[i * 2 + 1]; }
        __atomic_store_n(&tap_w[k], w, __ATOMIC_RELEASE);
    }
    cpu_load += 0.02f * ((float)((now_s() - t) * SR / BLK) - cpu_load);
}

static HANDLE th;
static DWORD WINAPI loop(void *u) {
    double next = now_s();
    DWORD ti = 0;
    HMODULE av = LoadLibraryA("avrt.dll");
    HANDLE (WINAPI *mm)(LPCSTR, LPDWORD) = av ? (void *)GetProcAddress(av, "AvSetMmThreadCharacteristicsA") : NULL;
    (void)u;
    _mm_setcsr(_mm_getcsr() | 0x8040); /* no denormals */
    if (!mm || !mm("Pro Audio", &ti)) SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_TIME_CRITICAL);
    while (run) {
        double t = now_s();
        int m = -1;
        for (int b = 0; b < NBUS && m < 0; b++) if (DO[b].open && t - DO[b].last < 0.25) m = b;
        if (m >= 0) {
            if ((int)fill(&DO[m]) >= DO[m].target + BLK) { WaitForSingleObject(ev, 4); continue; }
            next = t;
        } else { /* no output device: keep recording and meters alive on the system clock */
            if (t < next) { Sleep(1); continue; }
            if (t - next > 0.1) next = t;
            next += (double)BLK / SR;
        }
        render(NULL, NULL);
    }
    return 0;
}

/* ------------------------------------------------------------------ API */
static const wchar_t *folder(void) { /* where this file is, the networks are next to it */
    static wchar_t p[MAX_PATH]; HMODULE m = NULL;
    if (!p[0] && GetModuleHandleExW(6, (LPCWSTR)(void *)folder, &m) && GetModuleFileNameW(m, p, MAX_PATH)) { wchar_t *e = wcsrchr(p, L'\\'); if (e) *e = 0; }
    return p;
}
/* Listen to what a pair of speakers plays (k: 0 or 1). name NULL: stop. */
API int osp_hear(int k, const wchar_t *name) {
    int idx = NIN + 1 + k;
    if (k < 0 || k >= HEAR) return -1;
    osp_close(0, idx);
    if (!name) return 0;
    Sleep(5);
    dev_reset(&DI[idx], 2, SR);
    DI[idx].app = 1; DI[idx].tight = 1; DI[idx].target = DI[idx].base = 480 + 96;
    AP[idx].stop = 0; AP[idx].err = E_FAIL;
    wcsncpy(AP[idx].name, name, 255); AP[idx].name[255] = 0;
    AP[idx].up = CreateEventA(NULL, TRUE, FALSE, NULL);
    AP[idx].th = CreateThread(NULL, 0, app_loop, (void *)(intptr_t)idx, 0, NULL);
    WaitForSingleObject(AP[idx].up, 6000);
    int e = AP[idx].err;
    if (e) osp_close(0, idx);
    return e;
}
API void osp_me(const float *voice) { if (CL) clean_me(CL, folder(), voice); }
API void osp_listen(int on) { if (CL) clean_listen(CL, on); }
API int osp_heard(void) { return CL ? clean_heard(CL, NULL) : 0; }
API int osp_learned(float *voice) { const float *x = NULL; int n = CL ? clean_heard(CL, &x) : 0; return n ? clean_learn(folder(), x, n, voice) : -2; }
API int osp_learn(const float *x, int n, float *voice) { return clean_learn(folder(), x, n, voice); }
API void osp_test_slow(int again) { if (CL) clean_slow(CL, again); }
API void osp_clean_stat(float *o) { memset(o, 0, sizeof(float) * 8); if (CL) clean_stat(CL, o); }
/* the cleaner alone, for tests: mono mic and speakers in, mono out */
API int osp_clean_test(const float *mic, const float *ref, float *out, int n, float aec, float iso, float strict, float whis, float me, float room) {
    CleanSet s = {aec, iso, strict, whis, me, room}; float x[BLK * 2];
    if (run || !CL) return -1;
    _mm_setcsr(_mm_getcsr() | 0x8040);
    for (int i = 0; i + BLK <= n; i += BLK) {
        for (int k = 0; k < BLK; k++) x[k * 2] = x[k * 2 + 1] = mic[i + k];
        clean_block(CL, x, ref + i, BLK, &s, 1);
        for (int k = 0; k < BLK; k++) out[i + k] = x[k * 2];
    }
    return 0;
}
API int osp_init(const wchar_t *pa_dll, int start) {
    static int done = 0;
    if (!done) {
        InitializeCriticalSectionAndSpinCount(&cs, 4000);
        ev = CreateEventA(NULL, FALSE, FALSE, NULL);
        init_tables();
        for (int i = 0; i < NRN; i++) nr_win[i] = (float)sin(PI * (i + 0.5) / NRN);
        RNNModel *net = rnnoise_model_from_buffer(rnn_blob, (int)(rnn_blob_end - rnn_blob));
        for (int s = 0; s < NSTRIP; s++) {
            for (int i = 0; i < S_N; i++) SP[s][i] = SI[i].def;
            strip_ver[s] = 1;
            ISO[s] = rnnoise_create(net); if (!s) CL = clean_new(ISO[0], folder()); /* NULL would mean: use the simple noise removal */
            ST[s].iso.lvl = -75; ST[s].hv.seed = 12345 + s; ST[s].hv.ts = -1e9;
            ST[s].ps.ratio = 1; ST[s].ggain = 1; ST[s].dsg = 1; ST[s].duckg = 1;
        }
        for (int b = 0; b <= NBUS; b++) {
            for (int i = 0; i < B_N && b < NBUS; i++) BP[b][i] = BI[i].def;
            Bq k1 = {1.53512485958697, -2.69169618940638, 1.19839281085285, -1.69065929318241, 0.73248077421585, {{0}}};
            Bq k2 = {1, -2, 1, -1.99004745483398, 0.99007225036621, {{0}}};
            BU[b].k1 = k1; BU[b].k2 = k2;
        }
        for (int i = 0; i < G_N; i++) GP[i] = GI[i].def;
        InitializeCriticalSection(&tcs);
        if (!(tap[1] = calloc(TAPN * 2, sizeof(float))) || !(tap[0] = VirtualAlloc(NULL, sizeof(float) * 2 * TAPMAX, MEM_RESERVE, PAGE_READWRITE))) return -3;
        done = 1;
    }
    if (pa_dll) {
        HMODULE h = LoadLibraryW(pa_dll);
        if (!h) return -1;
        pOpen = (void *)GetProcAddress(h, "Pa_OpenStream");
        pStart = (void *)GetProcAddress(h, "Pa_StartStream");
        pClose = (void *)GetProcAddress(h, "Pa_CloseStream");
        pAbort = (void *)GetProcAddress(h, "Pa_AbortStream");
        if (!pOpen || !pStart || !pClose || !pAbort) return -2;
    }
    if (start && !run) {
        timeBeginPeriod(1);
        run = 1;
        th = CreateThread(NULL, 0, loop, NULL, 0, NULL);
    }
    return 0;
}
API void osp_shutdown(void) {
    for (int i = 0; i <= NIN + HEAR; i++) osp_close(0, i);
    for (int i = 0; i < NBUS; i++) osp_close(1, i);
    if (run) { run = 0; SetEvent(ev); WaitForSingleObject(th, 1000); CloseHandle(th); timeEndPeriod(1); }
}
API int osp_feed(int in, int bus) {
    if (in < 1 || in >= NIN || bus < -1 || bus >= NBUS || bus == REC) return -1;
    if (bus >= 0) osp_close(0, in);
    InterlockedExchange(&FEED[in], bus + 1);
    return 0;
}
/* Offline rendering for tests: in = mic then line, out = A, B, C, all stereo interleaved */
API int osp_test(const float *mic, const float *line, float *a, float *b, float *c, int frames) {
    float in[NIN * BLK * 2] = {0}, out[NBUS * BLK * 2];
    if (run) return -1;
    offline = 1;
    for (int i = 0; i + BLK <= frames; i += BLK) {
        memcpy(in, mic + i * 2, sizeof(float) * BLK * 2);
        memcpy(in + BLK * 2, line + i * 2, sizeof(float) * BLK * 2);
        render(in, out);
        memcpy(a + i * 2, out, sizeof(float) * BLK * 2);
        memcpy(b + i * 2, out + BLK * 2, sizeof(float) * BLK * 2);
        memcpy(c + i * 2, out + BLK * 4, sizeof(float) * BLK * 2);
    }
    return 0;
}
/* per strip: in, L, R, compressor dB, gate gain. per bus: L, R, limiter dB, LUFS. then: cpu, detected pitch. Peaks reset on read. */
API int osp_meters(float *o) {
    int n = 0;
    for (int s = 0; s < NSTRIP; s++) {
        Strip *q = &ST[s];
        o[n++] = lin2db(q->pin); o[n++] = lin2db(q->pk[0]); o[n++] = lin2db(q->pk[1]); o[n++] = q->gr; o[n++] = q->gate;
        q->pin = q->pk[0] = q->pk[1] = q->gr = 0;
    }
    for (int b = 0; b < NBUS; b++) {
        Bus *u = &BU[b];
        float ms = 0;
        for (int i = 0; i < 150; i++) ms += u->ms[i];
        o[n++] = lin2db(u->pk[0]); o[n++] = lin2db(u->pk[1]); o[n++] = u->gr;
        o[n++] = -0.691f + 10 * log10f(ms / 150 + 1e-10f);
        u->pk[0] = u->pk[1] = u->gr = 0;
    }
    o[n++] = cpu_load;
    o[n++] = ST[0].hv.f0;
    return n;
}
/* idx: strips, then buses. nb log-spaced bands from 30 Hz to 18 kHz in dB. */
API void osp_spectrum(int idx, float *o, int nb) {
    static float win[2048];
    Cx a[2048];
    if (idx < 0 || idx >= NSCOPE || nb < 1 || nb > 512) return;
    if (win[1024] == 0) for (int i = 0; i < 2048; i++) win[i] = 0.5f - 0.5f * cosf(2 * (float)PI * i / 2048);
    uint32_t w = scope_w;
    for (int i = 0; i < 2048; i++) {
        a[i].re = scope[idx][(w - 2048 + i) & 4095] * win[i];
        a[i].im = 0;
    }
    fft(a, 2048, 0);
    double grow_ = pow(600, 1.0 / nb), f1 = 30;
    for (int b = 0; b < nb; b++) {
        double f0 = f1;
        f1 *= grow_;
        int k0 = (int)(f0 * 2048 / SR), k1 = (int)(f1 * 2048 / SR);
        float m = 1e-9f;
        if (k0 < 1) k0 = 1;
        if (k1 <= k0) k1 = k0 + 1;
        for (int k = k0; k < k1 && k < 1024; k++) { float p = a[k].re * a[k].re + a[k].im * a[k].im; if (p > m) m = p; }
        o[b] = 10 * log10f(m) - 54.2f; /* a full-scale sine reads 0 dB */
    }
}
