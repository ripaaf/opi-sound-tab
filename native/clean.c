#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include <xmmintrin.h>
#include "clean.h"
#include "echo.h"
#include "net/net.h"
#include "whisper.h"
float rnnoise_process_whisper(struct DenoiseState *st, float *out, const float *in, Whisper *wh);

#define N (2 * CLH)
#define NAPS 100    /* the large network sleeps after 1 s without a voice */
#define MISS 6
#ifndef KEEP
#define KEEP 50     /* how far under your voice the end of a word may be, in dB */
#define FALL 0.03f  /* how fast your loudness is forgotten, dB for each 10 ms */
#define SOFTER 0.02f
#endif
#ifndef KMANY       /* whispers and knocks */
#define KMANY 3     /* knocks in two seconds that rule a whisper out */
#endif
#ifndef KDROP
#define KDROP 7     /* a knock is this much softer again (dB) */
#define KWAIT 7     /* after so many moments of 10 ms */
#define KHOLD 40    /* a whisper goes on for this long after it was last heard */
#endif
#ifndef AGREE
#define AGREE 29    /* the large network has to let this much of a whisper through (dB). Of a knock it never leaves more than -33 dB */
#define AGMIN -72
#define ALOUD 10
#define AGLONG 400  /* at least once in so many moments */
#define SWELL 7     /* so much soft up and down is a mouth, even with many hard sounds in between */
#define CALM 4      /* with less than this there was no mouth lately */
#endif
#define RING 300 /* the second network remembers 3 s */
#define LAY 6
#define HEADS 4
#define HD 64
#define RINGOUT (CLH * 16)
typedef struct {
    Net *n;
    float *re, *im, *emb, *cos, *sin, *bias, *k[LAY], *v[LAY], *kn, *vn, *yr, *yi, *st[6], *so[6];
    int ks[6], vs[6], ks2[6], vs2[6], sn[6];
    long long t;
} Person;
typedef struct { float mic[CLH], ref[CLH]; CleanSet s; int fresh; } Job;
struct Clean {
    struct DenoiseState *rn;
    Echo *ec;
    Net *voice; float *sp, *si, *se, *so, *init; int ns;
    Person *volatile me; volatile int known;
    float w1[N], w2[N];                 /* windows: of the voice network, of the second one */
    float a[N], o[N], b[N], q[N];       /* newest 20 ms and overlap, for both */
    float light[4][CLH]; int at;        /* what RNNoise made, waiting for the slower network */
    float skip, tone, toned, mix, dry[4][CLH], dov[CLH]; int dat;  /* what the mic hears, waiting for the slower network */
    float hush, before; int hits[2], opened, near_wh, pend, agree, spoilt, calm_for; float base; float hit, netdb, was[5]; /* knocks in this and the last second */
    float pg[161], ph, own;
    Whisper wh;
    float g, tg, lvl, vad, soft, lift, talk; int hold, lone, sure;
    Ec miss[MISS][ECF]; int mi, still, asleep; float net_ms;
    float gm[MISS], gs[5]; int quiet, young;   /* how far loud moments were turned down for the network. Moments without a voice, and since its memory was cleared */
    /* thread */
    Job job[4];
    float out[RINGOUT];
    volatile LONG posted, done, late, stop;
    int fill, blocks, fresh; long long in;
    HANDLE ev, th, ready;
    volatile float ms; volatile int slow, up; int calm, warm;
    int rest, good; volatile int again;   /* moments since the computer was too slow, trials that were quick enough, and how long to wait for the next one */
    float *heard; volatile LONG nheard, listen;
};
static float db2lin(float d) { return powf(10.f, d * 0.05f); }

static const wchar_t *in_folder(const wchar_t *folder, const wchar_t *name, wchar_t *buf) { _snwprintf(buf, 600, L"%ls\\%ls", folder, name); buf[599] = 0; return buf; }
Clean *clean_new(void *rnnoise, const wchar_t *folder) {
    wchar_t p[600]; int n;
    Clean *c = calloc(1, sizeof *c);
    if (!c) return NULL;
    c->rn = rnnoise; c->ec = echo_new();
    if (!c->ec) { free(c); return NULL; }
    for (int i = 0; i < N; i++) { double s = sin(M_PI / 2 * (i + 0.5) / CLH); c->w1[i] = (float)sin(M_PI / 2 * s * s); c->w2[i] = (float)sqrt(0.5 - 0.5 * cos(2 * M_PI * i / N)); }
    c->voice = net_open(in_folder(folder, L"voice.net", p));
    if (c->voice) {
        c->sp = net_io(c->voice, "spec", &n, NULL); c->si = net_io(c->voice, "state_in", &c->ns, NULL); c->se = net_io(c->voice, "spec_e", NULL, NULL);
        c->so = net_io(c->voice, "state_out", NULL, NULL); c->init = net_io(c->voice, "init", NULL, NULL);
        if (!c->sp || !c->si || !c->se || !c->so || !c->init || n != 962) { net_close(c->voice); c->voice = NULL; }
    }
    c->lvl = -75; c->wh.aloud = 999; c->blocks = 4; c->fresh = 1; c->mix = c->voice ? 0 : 1;
    return c;
}
static Person *person_new(const wchar_t *folder) {
    wchar_t w[600]; char name[24]; int s[6], ok = 1;
    static const char *st[6] = {"hb0", "cb0", "hb1", "cb1", "hm0", "cm0"};
    Person *p = calloc(1, sizeof *p);
    if (!p || !(p->n = net_open(in_folder(folder, L"person.net", w)))) { free(p); return NULL; }
#define IO(f, name) ok &= (p->f = net_io(p->n, name, NULL, s)) != NULL
    IO(re, "re"); IO(im, "im"); IO(emb, "emb"); IO(cos, "cos"); IO(sin, "sin"); IO(bias, "bias"); IO(yr, "yre"); IO(yi, "yim");
    ok &= (p->kn = net_io(p->n, "knew", NULL, p->ks2)) != NULL; ok &= (p->vn = net_io(p->n, "vnew", NULL, p->vs2)) != NULL;
    for (int i = 0; i < LAY && ok; i++) {
        snprintf(name, sizeof name, "k%d", i); ok &= (p->k[i] = net_io(p->n, name, NULL, p->ks)) != NULL;
        snprintf(name, sizeof name, "v%d", i); ok &= (p->v[i] = net_io(p->n, name, NULL, p->vs)) != NULL;
        ok &= (p->st[i] = net_io(p->n, st[i], &p->sn[i], NULL)) != NULL;
        snprintf(name, sizeof name, "%s_out", st[i]); ok &= (p->so[i] = net_io(p->n, name, NULL, NULL)) != NULL;
    }
    if (!ok) { net_close(p->n); free(p); return NULL; }
    return p;
}
static void person_clear(Person *p) {
    for (int i = 0; i < RING; i++) p->bias[i] = -1e9f;
    p->bias[RING] = 0; p->t = 0;
    for (int i = 0; i < 6; i++) memset(p->st[i], 0, sizeof(float) * p->sn[i]);
}
void clean_me(Clean *c, const wchar_t *folder, const float *voice) {
    if (!voice) { c->known = 0; return; }
    if (!c->me) {
        Person *p = person_new(folder);
        if (!p) return;
        person_clear(p); memcpy(p->emb, voice, sizeof(float) * 256);
        c->me = p;
    } else memcpy(c->me->emb, voice, sizeof(float) * 256);
    MemoryBarrier();
    c->known = 1;
}
int clean_learn(const wchar_t *folder, const float *x, int n, float *voice) {
    wchar_t w[600]; float a[N], loud = 0; Ec X[ECF]; int size = 0, T = 0;
    Net *id = net_open(in_folder(folder, L"person-id.net", w));
    if (!id) return -1;
    float *lp = net_io(id, "logpow", &size, NULL), *mask = net_io(id, "mask", NULL, NULL), *emb = net_io(id, "emb", NULL, NULL);
    int most = size / 161, hops = n / CLH - 1;
    float *e = malloc(sizeof(float) * (hops > 0 ? hops : 1));
    if (!lp || !mask || !emb || hops < 100 || !e) { free(e); net_close(id); return -2; }
    for (int h = 0; h < hops; h++) { float s = 1e-10f; for (int i = 0; i < N; i++) s += x[h * CLH + i] * x[h * CLH + i]; e[h] = 10 * log10f(s / N); if (e[h] > loud || h == 0) loud = e[h]; }
    for (int h = 0; h < hops && T < most; h++) { /* only the moments with a voice, with a little around them */
        int use = 0; for (int k = -8; k <= 8; k++) if (h + k >= 0 && h + k < hops && e[h + k] > loud - 32) use = 1;
        if (!use) continue;
        for (int i = 0; i < N; i++) a[i] = x[h * CLH + i] * sqrtf(0.5f - 0.5f * cosf(2 * (float)M_PI * i / N));
        ec_fft2(a, NULL, X, NULL);
        for (int k = 0; k < 161; k++) lp[T * 161 + k] = logf((X[k].re * X[k].re + X[k].im * X[k].im) / 9 + 1e-8f);
        mask[T++] = 1;
    }
    free(e);
    if (T >= 200) { net_run(id, 1); memcpy(voice, emb, sizeof(float) * 256); }
    net_close(id);
    return T >= 200 ? T : -2;
}
#define MOST (48000 * 7)
void clean_listen(Clean *c, int on) {
    c->listen = 0;
    if (!on) return;
    if (!c->heard) c->heard = malloc(sizeof(float) * MOST);
    c->nheard = 0; MemoryBarrier(); c->listen = c->heard != NULL;
}
int clean_heard(const Clean *c, const float **x) { if (x) *x = c->heard; return c->heard ? c->nheard : 0; }
void clean_fresh(Clean *c) { c->fresh = 1; }

/* y: 10 ms of voices. Leaves only the one that is known. */
static void only_me(Clean *c, float *y) {
    Person *p = c->me; Ec X[ECF]; float t[N];
    memmove(c->b, c->b + CLH, sizeof(float) * CLH); memcpy(c->b + CLH, y, sizeof(float) * CLH);
    for (int i = 0; i < N; i++) t[i] = c->b[i] * c->w2[i];
    ec_fft2(t, NULL, X, NULL);
    for (int k = 0; k < 161; k++) { p->re[k] = X[k].re / 3; p->im[k] = X[k].im / 3; }
    for (int i = 0; i < HD / 2; i++) { double a = fmod((double)p->t * pow(10000.0, -2.0 * i / HD), 2 * M_PI); p->cos[i] = (float)cos(a); p->sin[i] = (float)sin(a); }
    net_run(p->n, 1);
    int j = (int)(p->t % RING);
    for (int l = 0; l < LAY; l++) for (int h = 0; h < HEADS; h++) {
        memcpy(p->k[l] + (size_t)h * p->ks[1] + (size_t)j * p->ks[2], p->kn + (size_t)l * p->ks2[0] + (size_t)h * p->ks2[2], sizeof(float) * HD);
        memcpy(p->v[l] + (size_t)h * p->vs[1] + (size_t)j * p->vs[2], p->vn + (size_t)l * p->vs2[0] + (size_t)h * p->vs2[2], sizeof(float) * HD);
    }
    p->bias[j] = 0; p->t++;
    for (int i = 0; i < 6; i++) memcpy(p->st[i], p->so[i], sizeof(float) * p->sn[i]);
    /* the network decides how much of each frequency is you. The sound itself stays the original. */
    float sx = 1e-9f, sy = 1e-9f, hx = 1e-9f, hy = 1e-9f, g[161];
    for (int k = 0; k < 161; k++) {
        float yr = p->yr[k] * 3, yi = p->yi[k] * 3, a = X[k].re * X[k].re + X[k].im * X[k].im, b = yr * yr + yi * yi;
        if (k > 2) { sx += a; sy += b; }
        if (k >= 60 && k < 155) { hx += a; hy += b; }
        g[k] = sqrtf(b / (a + 1e-9f)); if (g[k] > 1) g[k] = 1;
    }
    /* a whisper has no voice to be known by, so it may pass */
    int soft = c->near_wh && c->wh.aloud >= 30;
    c->skip += (soft ? 0.5f : 0.15f) * (soft - c->skip);
    float r = sqrtf(sy / sx), hi = sqrtf(hy / hx); if (hi > 1) hi = 1;
    c->own += (r > c->own ? 0.5f : 0.25f) * (r - c->own);
    float sure = (c->own - 0.72f) / 0.2f; sure = sure < 0 ? 0 : sure > 1 ? 1 : sure; /* nearly all of it is you: then leave it alone */
    for (int k = 0; k <= CLH; k++) { float q = k < 158 ? g[k] : hi; q += (1 - q) * sure * 0.9f; q += (1 - q) * c->skip; X[k].re *= q; X[k].im *= q; }
    ec_ifft2(X, NULL, t, NULL);
    for (int i = 0; i < CLH; i++) { y[i] = c->q[i] + t[i] * c->w2[i]; c->q[i] = t[i + CLH] * c->w2[i + CLH]; }
}

void clean_hop(Clean *c, const float *mic, const float *ref, float *out, const CleanSet *s) {
    float e[CLH], gain[ECF], t[N], y[CLH]; Ec X[ECF];
    int iso = s->iso > 0.5f, me = s->me > 0.5f && c->known && c->me, full = c->voice && !c->slow;
    if (c->fresh) {
        c->fresh = 0;
        memset(c->a, 0, sizeof c->a); memset(c->o, 0, sizeof c->o); memset(c->b, 0, sizeof c->b); memset(c->q, 0, sizeof c->q); memset(c->light, 0, sizeof c->light); memset(c->dry, 0, sizeof c->dry); memset(c->dov, 0, sizeof c->dov);
        if (c->voice) memcpy(c->si, c->init, sizeof(float) * c->ns);
        for (int i = 0; i < 5; i++) c->gs[i] = 1;
        c->quiet = c->young = 0;
        if (c->me) person_clear(c->me);
        c->g = c->tg = 0; c->hold = 0; c->own = 0;
    }
    if (s->aec > 0.5f) echo_run(c->ec, mic, ref, e, gain);
    else { memcpy(e, mic, sizeof e); for (int k = 0; k < ECF; k++) gain[k] = 1; }
    c->talk = s->aec > 0.5f ? echo_near(c->ec) : 1;

    memmove(c->a, c->a + CLH, sizeof(float) * CLH); memcpy(c->a + CLH, e, sizeof(float) * CLH);
    for (int i = 0; i < N; i++) t[i] = c->a[i] * c->w1[i];
    ec_fft2(t, NULL, X, NULL);
    float all = 1e-6f, kept = 1e-6f; /* how much of the voice range was echo */
    for (int k = 0; k <= CLH; k++) {
        float p = X[k].re * X[k].re + X[k].im * X[k].im;
        if (k > 2 && k < 100) { all += p; kept += p * gain[k] * gain[k]; }
        X[k].re *= gain[k]; X[k].im *= gain[k];
    }
    if (!iso && !me) { /* only the echo */
        ec_ifft2(X, NULL, t, NULL);
        for (int i = 0; i < CLH; i++) { out[i] = c->o[i] + t[i] * c->w1[i]; c->o[i] = t[i + CLH] * c->w1[i + CLH]; }
        float g1 = 0.1f + 0.9f * c->talk;
        for (int i = 0; i < CLH; i++) { c->g += (g1 > c->g ? 0.004f : 0.0003f) * (g1 - c->g); out[i] *= c->g; }
        return;
    }
    float *room = c->dry[c->dat]; /* the same moment as what the large network is about to give: 40 ms ago */
    c->dat = (c->dat + 1) % 4;
    float real[CLH]; memcpy(real, room, sizeof real);
    if (s->room > 0.001f) {
        ec_ifft2(X, NULL, t, NULL);
        for (int i = 0; i < CLH; i++) { room[i] = c->dov[i] + t[i] * c->w1[i]; c->dov[i] = t[i + CLH] * c->w1[i + CLH]; }
    }
    /* knocks: far louder than the moment before. Several in a row are no whisper, whatever they sound like */
    float top = 1e-6f, pw = 1e-9f;
    for (int i = 0; i < CLH; i++) { float v = fabsf(e[i]); if (v > top) top = v; pw += v * v; }
    pw = 10 * log10f(pw / CLH);
    if (c->pend > 0 && --c->pend == 0 && pw < c->hit - KDROP) { c->hits[0]++; if (c->wh.swell < CALM) c->agree = 0; } /* over again a moment later: it was one. Without a mouth before it the whispering is over */
    if (!c->pend && 20 * log10f(top) > c->before + 20 && top > 0.004f) { c->pend = KWAIT; c->hit = pw; }
    c->before += (pw > c->before ? 0.1f : 0.4f) * (pw - c->before);
    if (++c->opened % 100 == 0) { c->hits[1] = c->hits[0]; c->hits[0] = 0; }
    /* RNNoise is quick and small. It says whether this is a voice, 30 ms before the large network's sound is ready, and it takes over for whispers and on slow computers. */
    float r[CLH], lo[CLH], ee = 0;
    float strict = s->strict;
    for (int i = 0; i < CLH; i++) lo[i] = e[i] * 32768.f;
    int knocks = full && (!c->agree || (c->hits[0] + c->hits[1] >= KMANY && c->wh.swell < SWELL && c->agree < AGLONG - 30));
    c->hush = pw > -16 ? 25 : c->hush > 0 ? c->hush - 1 : 0; /* and nobody whispers that loud */
    int no = knocks || c->hush > 0;
    c->wh.amt = no ? 0 : s->whis; c->wh.known = !no && c->near_wh; c->wh.lvl = c->wh.known ? fmaxf(c->lvl - 46 + 16 * strict, -68) : fmaxf(c->lvl - 38 + 16 * strict, -62);
    c->vad = rnnoise_process_whisper(c->rn, r, lo, &c->wh);
    for (int i = 0; i < CLH; i++) { r[i] *= 1.f / 32768.f; ee += r[i] * r[i]; }
    ee = 10 * log10f(ee / CLH + 1e-10f) + 12 * log10f(kept / all);
    /* Nobody has talked for a while: the large network sleeps, which saves most of the work. It wakes at the first hint of a voice, 30 ms before that is needed, and first looks at what it missed. */
    float peak = 1e-6f; for (int i = 0; i < N; i++) { float v = fabsf(c->a[i]); if (v > peak) peak = v; }
    c->gm[c->mi] = peak > 0.7f ? 0.7f / peak : 1; /* a shout or a bang beyond full scale would confuse it */
    Ec *miss = c->miss[c->mi]; memcpy(miss, X, sizeof X); c->mi = (c->mi + 1) % MISS;
    int hint = c->vad > 0.08f || c->hold > 0 || c->wh.open || c->wh.run > 3;
    c->still = hint ? 0 : c->still + 1;
    if (full && (c->still < NAPS || c->young < NAPS)) {
        int back = c->asleep ? (int)fminf(MISS - 1, 3.5f / (c->net_ms + 0.05f)) : 0;
        c->asleep = 0;
        for (int b = back; b >= 0; b--) {
            int w = (c->mi + 2 * MISS - 1 - b) % MISS;
            const Ec *x = c->miss[w]; float g = c->gm[w]; LARGE_INTEGER t0, t1, f;
            memmove(c->gs, c->gs + 1, sizeof(float) * 4); c->gs[4] = g;
            QueryPerformanceFrequency(&f); QueryPerformanceCounter(&t0);
            for (int k = 0; k <= CLH; k++) { c->sp[2 * k] = x[k].re * g; c->sp[2 * k + 1] = x[k].im * g; }
            net_run(c->voice, 1);
            memcpy(c->si, c->so, sizeof(float) * c->ns);
            QueryPerformanceCounter(&t1); c->net_ms += 0.05f * ((float)((t1.QuadPart - t0.QuadPart) * 1000.0 / f.QuadPart) - c->net_ms);
        }
        float back_up = c->gs[0] > 0.01f ? 1 / c->gs[0] : 1, got = 1e-9f; /* what comes out belongs to the moment 4 steps ago */
        for (int k = 0; k <= CLH; k++) { X[k].re = c->se[2 * k] * back_up; X[k].im = c->se[2 * k + 1] * back_up; }
        ec_ifft2(X, NULL, t, NULL);
        /* It remembers how loud you were, and takes whoever is much softer for somebody far away. That also hits you, after a shout or a bang.
         * So whenever nobody has talked for a moment it starts afresh, and gets to know the room again before it sleeps. */
        for (int i = 0; i < N; i++) got += t[i] * t[i];
        c->netdb = 10 * log10f(got / N);
        /* the large network lets parts of a whisper through, and nothing of a knock or a hiss. So it has to agree now and then */
        memmove(c->was, c->was + 1, sizeof(float) * 4); c->was[4] = pw;
        c->toned *= 0.998f;
        if (c->wh.aloud == 0) { c->tone += (c->toned > 1 ? 0.1f : 1) * (pw - c->tone); c->toned++; } /* how loud they are when it is no whisper, if they talked aloud lately */
        if (c->wh.aloud < 30 || (c->vad > 0.9f && c->toned > ALOUD && pw > c->tone - 8)) c->agree = 0; /* what is left of a spoken word says nothing about the knock after it */
        else if (c->netdb > c->was[0] - AGREE && c->netdb > AGMIN && ((c->wh.like && c->wh.run > 4) || (c->wh.trust > 0.55f && c->wh.swell > SWELL)) && c->vad < 0.9f) c->agree = AGLONG;
        else if (c->agree > 0) c->agree--;
        c->quiet = c->netdb > -60 ? 0 : c->quiet + 1;
        if (c->young < 100000) c->young++;
        /* a bang in between spoils it again, so then once more when the bangs are over */
        c->base = pw < c->base ? pw : c->base + 0.02f;
        if (pw > c->base + 15) { c->spoilt = 1; c->calm_for = 0; } else c->calm_for++;
        if (c->quiet == 120 || (c->quiet > 120 && c->spoilt && c->calm_for == 40) || (c->quiet > 45 && c->young > 45 && c->wh.like && c->wh.run == 3 && !c->agree && c->toned > ALOUD)) /* or when something starts that may be a whisper */ { memcpy(c->si, c->init, sizeof(float) * c->ns); c->young = 0; c->spoilt = 0; }
    } else { memset(t, 0, sizeof t); c->asleep = full; c->netdb = -100; }
    for (int i = 0; i < CLH; i++) { y[i] = c->o[i] + t[i] * c->w1[i]; c->o[i] = t[i + CLH] * c->w1[i + CLH]; }

    float *old = c->light[c->at]; /* 30 ms ago */
    c->at = (c->at + 1) % 3;
    c->near_wh = no ? 0 : c->wh.open || c->agree == AGLONG ? KHOLD : c->near_wh > 0 ? c->near_wh - 1 : 0;
    float en = 1e-9f, el = 1e-9f; for (int i = 0; i < CLH; i++) { en += y[i] * y[i]; el += old[i] * old[i]; }
    float want = !full || (c->near_wh && el > 0.5f * en) ? 1 : 0; /* of a whisper, whichever of the two has more of it */
    for (int i = 0; i < CLH; i++) { c->mix += 0.002f * (want - c->mix); y[i] += c->mix * (old[i] - y[i]); }
    memcpy(old, r, sizeof r);

    if (s->room > 0.001f) for (int i = 0; i < CLH; i++) y[i] += s->room * (real[i] - y[i]);
    if (c->listen && c->vad > 0.5f && ee > -60 && c->talk > 0.7f && c->nheard + CLH <= MOST) { memcpy(c->heard + c->nheard, y, sizeof y); c->nheard += CLH; }
    if (me && !c->asleep) only_me(c, y);
    else if (me) for (int i = 0; i < CLH; i++) { y[i] = c->q[i]; c->q[i] = 0; c->b[i] = c->b[i + CLH]; c->b[i + CLH] = 0; }

    if (iso) {
        /* Between words everything is shut. A sound opens it only if it is a voice, not far quieter than yours (a TV, someone in the next room), and not the speakers. */
        c->lone = c->talk < 0.25f ? c->lone + 1 : 0;
        int echo = c->lone > (c->hold > 0 ? 15 : 4); /* once you talk it stays open for the short moments in which the speakers are louder */
        int play = s->aec > 0.5f && echo_playing(c->ec);
        float ny = 1e-10f; for (int i = 0; i < CLH; i++) ny += y[i] * y[i];
        ny = 10 * log10f(ny / CLH);
        float heard = full ? fminf(ee, c->netdb) : ee; /* a bang is loud for the small network, but nothing for the large one */
        if (c->vad > 0.6f && heard > c->lvl && !echo && (!play || c->talk > 0.8f)) c->lvl += (play ? 0.03f : 0.12f) * (heard - c->lvl); /* while something plays, only what is surely you counts */
        else if (c->vad > 0.6f && heard > c->lvl - 30 && heard > -60 && !echo) c->lvl += SOFTER * (heard - c->lvl); /* you talk more softly now */
        else if (c->lvl > -75) c->lvl -= c->lvl > -30 ? FALL : 0.006f; /* a shout is soon forgotten */
        float lim = c->lvl - 34 + 22 * strict; /* loud enough to be you. Once open, soft word endings may be 18 dB quieter */
        if (play) lim = fmaxf(lim + 7, -46);
        /* Open it stays as long as the network still gives you something: the end of a word is soft, and the network has thrown out all that is no voice */
        int voice = c->hold > 0 ? (c->vad > 0.15f + 0.3f * strict && ee > lim - 18) || (full && ny > c->lvl - KEEP + 18 * strict) : c->vad > 0.3f + 0.35f * strict && ee > lim && c->talk > 0.5f;
        if (!voice && full && !c->hold && c->vad > 0.2f && ny > lim + 4 && c->talk > 0.5f) voice = 1; /* a soft start that the small network missed */
        if (play && !c->hold) { c->sure = voice ? c->sure + 1 : 0; if (c->sure < 3) voice = 0; } /* the sound itself comes 30 ms later, so this waits without cutting anything */
        if (echo) voice = 0;
        if (voice) c->hold = 30 - (int)(12 * strict); else if (c->hold > 0) c->hold--;
        if (echo && c->hold > 4) c->hold = 4;
        if ((c->wh.open || c->near_wh > KHOLD / 2) && !echo && c->hold < 14) c->hold = 14;
        /* a whisper is far quieter than a voice: bring it up to 10 dB closer, slowly, and only while nothing is spoken aloud */
        float up = 0;
        if (c->wh.whispering && c->lvl > -60) {
            if (c->wh.open) c->soft += (c->soft < -90 ? 1 : 0.05f) * (ee - c->soft);
            up = fminf(fmaxf(c->lvl - 8 - c->soft, 0), 10);
        } else c->soft = -100;
        c->lift += (up > c->lift ? 0.05f : 0.3f) * (up - c->lift);
        c->tg = c->hold > 0 ? db2lin(c->lift) : db2lin(-90 * strict);
    } else c->tg = 1;
    const float a = 1 - expf(-1.f / (4 * 48)), d = 1 - expf(-1.f / (90 * 48));
    for (int i = 0; i < CLH; i++) { c->g += (c->tg > c->g ? a : d) * (c->tg - c->g); out[i] = y[i] * c->g; }
}

/* ------------------------------------------------------------------ its own thread, so a slow moment never stops the other sounds */
static void work(Clean *c) {
    while (c->done != c->posted) {
        LONG h = c->done; Job *j = &c->job[h & 3]; LARGE_INTEGER a, b, f;
        QueryPerformanceFrequency(&f); QueryPerformanceCounter(&a);
        if (j->fresh) c->fresh = 1;
        clean_hop(c, j->mic, j->ref, c->out + (size_t)(h & 15) * CLH, &j->s);
        QueryPerformanceCounter(&b);
        float ms = (float)((b.QuadPart - a.QuadPart) * 1000.0 / f.QuadPart);
        c->ms += 0.02f * (ms - c->ms);
        MemoryBarrier();
        InterlockedIncrement(&c->done);
        if (c->ready) SetEvent(c->ready);
    }
}
/* The computer was too slow for the large network, so the small one cleans alone. That may have been one busy moment, so now and then
 * the large one runs along after the work is done, unheard, and when it is quick enough many times in a row it takes over again. */
#define TRIALS 50
static void retry(Clean *c) {
    LARGE_INTEGER a, b, f;
    if (++c->rest < c->again) return;
    QueryPerformanceFrequency(&f); QueryPerformanceCounter(&a);
    net_run(c->voice, 1);
    QueryPerformanceCounter(&b);
    float ms = (float)((b.QuadPart - a.QuadPart) * 1000.0 / f.QuadPart);
    c->net_ms += 0.1f * (ms - c->net_ms);
    if (ms > 6) { c->rest = c->good = 0; return; }
    if (++c->good < TRIALS) return;
    memcpy(c->si, c->init, sizeof(float) * c->ns);
    c->young = c->quiet = c->rest = c->good = 0; c->asleep = 1;
    MemoryBarrier();
    c->slow = 0;
}
void clean_slow(Clean *c, int again) { c->again = again; c->rest = c->good = 0; c->slow = 1; }
static DWORD WINAPI loop(void *u) {
    Clean *c = u; DWORD ti = 0;
    HMODULE av = LoadLibraryA("avrt.dll");
    HANDLE (WINAPI *mm)(LPCSTR, LPDWORD) = av ? (void *)GetProcAddress(av, "AvSetMmThreadCharacteristicsA") : NULL;
    _mm_setcsr(_mm_getcsr() | 0x8040);
    if (!mm || !mm("Pro Audio", &ti)) SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_TIME_CRITICAL);
    { /* touch all of the memory once, so the first real piece is not late */
        float z[CLH] = {0}, o[CLH]; CleanSet s = {0, 1, 0.6f, 0, 0, 0};
        for (int i = 0; i < 5; i++) clean_hop(c, z, z, o, &s);
        c->fresh = 1; c->up = 1;
    }
    while (!c->stop) { WaitForSingleObject(c->ev, 200); LONG was = c->done; work(c); if (c->slow && c->voice && c->done != was && c->done == c->posted) retry(c); }
    return 0;
}
void clean_block(Clean *c, float *x, const float *ref, int n, const CleanSet *s, int wait) {
    static float mic[CLH], spk[CLH];
    if (!wait && !c->th) { c->ev = CreateEventA(NULL, FALSE, FALSE, NULL); c->ready = CreateEventA(NULL, FALSE, FALSE, NULL); c->th = CreateThread(NULL, 0, loop, c, 0, NULL); }
    if (!wait && !c->up) { memset(x, 0, sizeof(float) * 2 * n); return; }
    if (c->warm < 200) c->warm++;
    for (int i = 0; i < n; i++) {
        mic[c->fill] = 0.5f * (x[i * 2] + x[i * 2 + 1]); spk[c->fill] = ref ? ref[i] : 0;
        if (++c->fill < CLH) continue;
        c->fill = 0;
        if (c->posted - c->done >= 4) continue; /* hopelessly behind: this piece is lost */
        Job *j = &c->job[c->posted & 3];
        memcpy(j->mic, mic, sizeof mic); memcpy(j->ref, spk, sizeof spk); j->s = *s; j->fresh = 0;
        c->in = (long long)(c->posted + 1) * CLH;
        MemoryBarrier();
        InterlockedIncrement(&c->posted);
        if (wait) work(c); else SetEvent(c->ev);
    }
    /* where to read: far enough behind that the piece is normally ready */
    long long at = c->in + c->fill - CLH - (long long)c->blocks * n;
    int have = at >= 0 && (at + n - 1) / CLH < c->done;
    /* Windows asks for sound in bursts, so several blocks are made at once and there is time to wait a moment for this one */
    if (!have && !wait && at >= 0) {
        LARGE_INTEGER a, b, f; QueryPerformanceFrequency(&f); QueryPerformanceCounter(&a); b = a;
        while (!have && (b.QuadPart - a.QuadPart) * 100 < f.QuadPart) { WaitForSingleObject(c->ready, 2); have = (at + n - 1) / CLH < c->done; QueryPerformanceCounter(&b); } /* 10 ms at most, the outputs have more than that in store */
    }
    if (!have) {
        memset(x, 0, sizeof(float) * 2 * n);
        if (at >= 0) {
            c->calm = 0;
            if (c->warm >= 200) InterlockedIncrement(&c->late);
            if (c->warm < 200) { } /* everybody is late on the first day */
            else if (c->blocks < 8) c->blocks++; /* a little more patience from now on */
            else if (c->ms > 8 && !c->slow) clean_slow(c, c->again ? (c->again < 30000 ? c->again * 2 : 60000) : 1500); /* 15 s, and longer each time it happens again */
        }
        return;
    }
    if (!wait && ++c->calm > 375 * 30 && c->blocks > 3 && c->blocks * 2.67f > c->ms * 1.6f + 5.3f) { c->blocks--; c->calm = 0; }
    for (int i = 0; i < n; i++) x[i * 2] = x[i * 2 + 1] = c->out[(at + i) % RINGOUT];
}
void clean_stat(const Clean *c, float *o) {
    o[0] = c->voice && !c->slow ? 2 : 1; o[1] = c->ms; o[2] = (float)c->late; o[3] = 10 + c->blocks * 128 / 48.f + 50 + (c->known ? 10 : 0);
    o[4] = echo_gone(c->ec); o[5] = c->talk; o[6] = (float)c->known; o[7] = echo_delay(c->ec) * 10.f;
}
