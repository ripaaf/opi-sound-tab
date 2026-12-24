/* The neural network was taught that hiss is noise, and a whisper is nothing but hiss, so it wipes whispers out.
   This finds whispers next to it and opens the network's filter for them. How they differ from noise:
   key and mouse clicks are over in a moment, a fan always sounds the same, hum, music and voices have tones, rumble is low.
   A whisper lasts, has no tone, sits above 500 Hz, and its colour keeps moving because the mouth does. */
#include <math.h>
#define WHN 32  /* the network's bands */
#define WHW 6   /* wide bands, to follow the mouth */
#define WHH 32  /* history, frames of 10 ms */
typedef struct {
    float amt, lvl;         /* in: 1 = keep whispers, 0 = off; quietest level (dB) that counts */
    int known;              /* in: this certainly is whispering, so quieter and less typical moments belong to it too */
    int open, whispering, like;   /* out: this moment is a whisper; you are whispering and not talking */
    int t, run, bad, since, aloud; /* frames: since the start, this sound lasts, click ignored for, since the last sure whisper, since something was said aloud */
    float fl[WHN], sm[WHN], g[WHN], k;
    float peak, ton, pk, low, live;
    float P1[108], P2[108], hist[WHH][WHW], lev[WHH];
    float swell, e1, e2, s1; int jump; /* a mouth swells up and down softly, a knock starts at once and only dies away */
    float trust, tail[480]; /* tail: the 10 ms before */
    float dbg[10];
} Whisper;

#ifdef WHISPER_CODE
#define WHDB -84.3f /* so that full scale is 0 dB */
static void whisper_silence(Whisper *w) { w->open = w->run = w->like = 0; if (++w->since > 120) w->trust = w->whispering = 0; }
static const int WHE[WHW + 1] = {10, 20, 32, 50, 80, 120, 180}; /* 50 Hz each */

/* X: newest spectrum (481 bins of 50 Hz), Ex: its bands, Ed: bands of the frame before (the one that is being cleaned), x: newest 10 ms */
static void whisper_gains(Whisper *w, const kiss_fft_cpx *X, const float *Ex, const float *Ed, const float *x, float vad, float *g) {
    float P[181], hi = 1e-3f, lo = 1e-3f;
    for (int i = 0; i <= 180; i++) P[i] = X[i].r * X[i].r + X[i].i * X[i].i + 1e-9f;
    for (int i = 10; i < 160; i++) hi += P[i];
    for (int i = 3; i < 8; i++) lo += P[i];
    float e = 10 * log10f(hi) + WHDB, low = 10 * log10f(lo / hi);

    /* room noise per band: the quietest it gets, creeping up slowly */
    float snr = 0;
    for (int i = 0; i < WHN; i++) {
        w->sm[i] += (w->t ? 0.3f : 1) * (Ex[i] - w->sm[i]);
        if (!w->t || w->sm[i] < w->fl[i]) w->fl[i] = fmaxf(w->sm[i], 0.01f);
        else w->fl[i] *= 1.007f; /* 3 dB per second */
        if (i > 4 && i < 26) snr += log10f((Ex[i] + 1e-6f) / (w->fl[i] + 1e-6f));
    }
    snr *= 10.f / 21;

    /* tones: peaks between neighbouring bins, and peaks that stay where they were 20 ms ago */
    float ton = 0, ma = 0, mb = 0, ab = 0, aa = 0, bb = 0, Q[108], sum = 0;
    for (int i = 8; i < 17; i++) sum += P[i];
    for (int i = 0; i < 108; i++) {
        float loc = sum / 9;
        ton += logf(P[i + 12] / loc);
        Q[i] = P[i + 12] / loc; ma += Q[i]; mb += w->P2[i];
        sum += P[i + 17] - P[i + 8];
        if (sum < 1e-9f) sum = 1e-9f;
    }
    ton /= 108; ma /= 108; mb /= 108;
    for (int i = 0; i < 108; i++) { float a = Q[i] - ma, b = w->P2[i] - mb; ab += a * b; aa += a * a; bb += b * b; }
    float pk = ab / sqrtf(aa * bb + 1e-9f);
    memcpy(w->P2, w->P1, sizeof Q); memcpy(w->P1, Q, sizeof Q);

    /* clicks: one loud millisecond, and much less right after it */
    float b[20], prev = w->tail[0], imp = 0; int at = 0;
    for (int j = 0; j < 20; j++) {
        b[j] = 1e-6f;
        for (int i = 0; i < 48; i++) { int n = j * 48 + i; float v = n < 480 ? w->tail[n] : x[n - 480]; b[j] += (v - prev) * (v - prev); prev = v; }
        if (b[j] > b[at]) at = j;
    }
    if (at < 14) { float m = 0; int n = 0; for (int j = at + 2; j < 20 && n < 10; j++, n++) m += b[j]; imp = b[at] / (m / n); }
    memcpy(w->tail, x, sizeof w->tail);

    float s0 = (e + w->e1 + w->e2) / 3, rise = s0 - w->s1;
    int sudden = e > w->e2 + 8 && e > -66;
    w->swell = w->swell * 0.985f - (sudden && !w->jump);
    w->jump = sudden ? 4 : w->jump > 0 ? w->jump - 1 : 0;
    if (!w->jump && rise > 0.35f && e > -66) w->swell += fminf(rise, 3);
    w->e2 = w->e1; w->e1 = e; w->s1 = s0;

    /* how long this sound lasts, and what it was like so far */
    w->peak = e > w->peak - 1 ? e : w->peak - 1;
    int loud = snr > 7 && e > w->lvl && e > w->peak - 12;
    if (imp > 18) w->bad = 7;
    else if (w->bad > 0) w->bad--;
    if (loud) {
        float a = w->run < 8 ? 1.f / (w->run + 1) : 0.125f;
        w->ton += a * (ton - w->ton); w->pk += a * (pk - w->pk); w->low += a * (low - w->low);
        w->run++;
    } else { w->run = 0; w->peak = fmaxf(e, w->lvl); }

    /* does its colour move? a fan, a hiss or a long breath does not */
    int h = w->t % WHH; float wide[WHW], mean = 0;
    for (int j = 0; j < WHW; j++) { float s = 1e-6f; for (int i = WHE[j]; i < WHE[j + 1]; i++) s += P[i]; wide[j] = 10 * log10f(s); mean += wide[j] / WHW; }
    for (int j = 0; j < WHW; j++) w->hist[h][j] = wide[j] - mean;
    w->lev[h] = e;
    float live = 0; int n = w->run < 24 ? w->run : 24;
    if (n >= 6) {
        int half = n / 2;
        for (int j = 0; j < WHW; j++) {
            float p = 0, q = 0;
            for (int i = 0; i < half; i++) { p += w->hist[(h - i + WHH) % WHH][j]; q += w->hist[(h - n + 1 + i + WHH) % WHH][j]; }
            live += (p - q) * (p - q) / (half * half);
        }
        live = sqrtf(live / WHW);
    }
    w->live = fmaxf(live, w->live * 0.97f);
    /* a real voice: that one the network knows. What follows it has to prove itself again */
    if (loud && vad > 0.85f && ((low > -3 && w->pk > 0.09f) || pk > 0.35f)) w->aloud = 0; else if (w->aloud < 999) w->aloud++;
    if (w->aloud < 25) w->live = w->trust = 0;

    int like = loud && !w->bad && w->ton > -0.9f && w->pk < 0.2f && w->low < (w->trust > 0.55f ? -3 : -5); /* sounds like a whisper right now */
    int sure = like && w->run >= 8 && w->live > 2.2f;
    if (sure) { w->trust = fminf(1, w->trust + 0.1f); w->since = 0; }
    else if (++w->since > 120) w->trust = 0; /* whispering is over after 1.2 s */
    if (w->run > 60 && w->live < 2.2f) for (int i = 0; i < WHN; i++) w->fl[i] += 0.1f * (w->sm[i] - w->fl[i]); /* steady: that is the room */
    int go = w->amt > 0.5f && (sure || (w->trust > 0.55f && like && (w->since < 25 || w->run > 2)) || (w->open && loud && !w->bad && w->since < 12) || (w->known && loud && !w->bad && w->pk < 0.3f && w->aloud >= 25));
    w->open = go; w->like = like;
    w->whispering = w->amt > 0.5f && w->trust > 0.55f;
    w->k += (go ? 0.7f : 0.25f) * ((go ? 1.f : 0.f) - w->k);
    w->t++;

    for (int i = 0; i < WHN; i++) {
        float r = 1 - 2.5f * w->fl[i] / (Ed[i] + 1e-6f), q = r > 0 ? sqrtf(r) : 0;
        if (i < 3) q *= i == 0 ? 0 : i == 1 ? 0.25f : 0.6f; /* breath that hits the mic */
        w->g[i] += 0.6f * (q - w->g[i]);
        if (w->k > 0.02f) g[i] = fmaxf(g[i], w->k * w->g[i]);
    }
#ifdef WHDEBUG
    float d[10] = {e, snr, w->ton, w->pk, w->low, imp, w->live, (float)w->run, w->trust, (float)(like + 2 * sure + 4 * go)};
    memcpy(w->dbg, d, sizeof d);
#endif
}
#endif
