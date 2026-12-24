/* Human voice changer. The old shifter moves pitch and mouth size together, which sounds like a chipmunk.
   This one cuts the voice into single vocal cord pulses and lays them down again: how often gives the pitch,
   how much each one is squeezed gives the size of the mouth and throat (the formants). */
#define HSZ 8192
#define HD 1536 /* delay: 32 ms */
typedef struct {
    float b[HSZ], m[HSZ], o[HSZ], br[HSZ];
    uint32_t w, seed;
    int64_t base;           /* samples since the start, so marks can be plain numbers */
    double ts, ta, tb, vph; /* next pulse to lay down, last pulse found in the input, next breath, vibrato */
    float dec[1024];
    int di, dc, nv, k, lag, pol;
    float f0, mean, bh[2], bg;
    Bq lp, lo, hi;
} Hv;
static inline float hv_rand(Hv *h) { h->seed = h->seed * 1664525u + 1013904223u; return (float)(int32_t)h->seed * (1.f / 2147483648.f); }
static inline float hv_at(const float *b, double pos) {
    int64_t i = (int64_t)floor(pos);
    return herm(b[(i - 1) & (HSZ - 1)], b[i & (HSZ - 1)], b[(i + 1) & (HSZ - 1)], b[(i + 2) & (HSZ - 1)], (float)(pos - (double)i));
}
/* pitch of the last 50 ms, at 12 kHz: 68 Hz to 600 Hz. 0 = no voice (s, f, breath, silence) */
static void hv_detect(Hv *h) {
    enum { N = 420, L0 = 20, L1 = 176 };
    float x[N + L1], ac[L1 + 1], r0 = 1e-9f, e = 1e-9f, best = 0;
    for (int i = 0; i < N + L1; i++) x[i] = h->dec[(h->di - N - L1 + i) & 1023];
    for (int i = 0; i < N; i++) r0 += x[i] * x[i];
    for (int i = L0 - 1; i < L0 - 1 + N; i++) e += x[i] * x[i];
    if (r0 < N * 2e-7f) { h->f0 = 0; h->lag = 0; return; }
    for (int l = L0 - 1; l < L1; l++) {
        float c0 = 0, c1 = 0, c2 = 0, c3 = 0;
        for (int i = 0; i < N; i += 4) { c0 += x[i] * x[i + l]; c1 += x[i + 1] * x[i + l + 1]; c2 += x[i + 2] * x[i + l + 2]; c3 += x[i + 3] * x[i + l + 3]; }
        ac[l] = (c0 + c1 + c2 + c3) / sqrtf(r0 * (e > 1e-9f ? e : 1e-9f));
        if (h->lag && abs(l - h->lag) <= h->lag / 7) ac[l] += 0.06f; /* a voice does not jump, a mistake does */
        if (l >= L0 && ac[l] > best) best = ac[l];
        e += x[l + N] * x[l + N] - x[l] * x[l];
    }
    int bl = 0;
    if (best > (h->lag ? 0.5f : 0.62f))
        for (int l = L0; l < L1 - 1; l++) if (ac[l] > 0.87f * best && ac[l] >= ac[l - 1] && ac[l] >= ac[l + 1]) { bl = l; break; }
    h->lag = bl;
    if (!bl) { h->f0 = 0; return; }
    float a = ac[bl - 1], b = ac[bl], c = ac[bl + 1], d = a - 2 * b + c, fr = fabsf(d) < 1e-9f ? 0 : 0.5f * (a - c) / d;
    h->f0 = 12000.f / (bl + clampf(fr, -0.5f, 0.5f));
    h->nv++;
    float al = 1.f / h->nv, l2 = log2f(h->f0);
    h->mean += (al > 0.0012f ? al : 0.0012f) * (l2 - h->mean); /* how high this person normally talks */
}
/* listens only. Runs all the time on the mic, so a voice fits from its very first word */
static void hv_listen(Hv *h, const float *x) {
    for (int i = 0; i < BLK; i++) {
        float v = 0.5f * (x[i * 2] + x[i * 2 + 1]), l = bq(&h->lp, 0, v);
        h->b[h->w & (HSZ - 1)] = v;
        h->m[h->w & (HSZ - 1)] = l;
        h->w++; h->base++;
        if (++h->dc % 4 == 0) { h->dec[h->di] = l; h->di = (h->di + 1) & 1023; }
    }
    if (h->dc >= 256) { h->dc = 0; hv_detect(h); }
}
static float hv_corr(const Hv *h, int64_t a, int64_t b, int half) {
    float c = 0, e = 1e-9f;
    for (int i = -half; i < half; i += 4) { float u = h->m[(a + i) & (HSZ - 1)], v = h->m[(b + i) & (HSZ - 1)]; c += u * v; e += v * v; }
    return c / sqrtf(e);
}
/* move the input mark to the pulse nearest to "to" */
static void hv_mark(Hv *h, double to, double P) {
    int half = (int)(P * 0.5), r = (int)(P * 0.13) + 2;
    if (to - h->ta > 3 * P || h->ta > to + P) { /* the voice just started: take the strongest peak */
        float best = 0;
        int64_t at = (int64_t)to;
        for (int i = -half; i < half; i++) { float v = h->m[((int64_t)to + i) & (HSZ - 1)]; if (fabsf(v) > best) { best = fabsf(v); at = (int64_t)to + i; h->pol = v < 0 ? -1 : 1; } }
        h->ta = (double)at;
        return;
    }
    while (h->ta + P * 0.5 < to) {
        int64_t from = (int64_t)floor(h->ta), c0 = (int64_t)floor(h->ta + P + 0.5), bi = c0, pk = c0;
        float best = -1e9f, pv = -1e9f;
        for (int i = -r; i <= r; i += 2) { float c = hv_corr(h, from, c0 + i, half); if (c > best) { best = c; bi = c0 + i; } }
        float a = hv_corr(h, from, bi - 1, half), b = hv_corr(h, from, bi, half), c = hv_corr(h, from, bi + 1, half), d = a - 2 * b + c;
        for (int i = -r; i <= r; i++) { float v = h->pol * h->m[(bi + i) & (HSZ - 1)]; if (v > pv) { pv = v; pk = bi + i; } }
        double fr = fabsf(d) < 1e-9f ? 0 : 0.5 * (a - c) / d;
        h->ta = (double)bi + (fr > 1 ? 1 : fr < -1 ? -1 : fr) + (h->ta - (double)from) + 0.06 * (double)(pk - bi); /* the last term stops a slow drift away from the pulse */
    }
}
static void hv_lay(Hv *h, float *dst, double ts, double ta, double H, double g, float amp) {
    int64_t i0 = (int64_t)ceil(ts - H), i1 = (int64_t)floor(ts + H);
    double st = PI / H, cr = cos(st), sr = sin(st), c = cos(st * ((double)i0 - ts)), s = sin(st * ((double)i0 - ts));
    for (int64_t i = i0; i <= i1; i++) {
        dst[i & (HSZ - 1)] += amp * (float)(0.5 + 0.5 * c) * hv_at(h->b, ta + ((double)i - ts) * g);
        double t = c * cr - s * sr;
        s = s * cr + c * sr; c = t;
    }
}
static void hv_process(Hv *h, float *x, const float *p) {
    double end = (double)(h->base - HD), start = end - BLK;
    if (h->ts < start - 4 || h->ts > end + 2500) { /* switched on */
        memset(h->o, 0, sizeof h->o); memset(h->br, 0, sizeof h->br);
        h->ts = h->tb = start; h->ta = start - 1e6;
    }
    float mean = h->nv > 4 ? h->mean : h->f0 > 0 ? log2f(h->f0) : 7;
    float semis = p[S_pitch], form = p[S_form];
    if (p[S_aim] > 1) {
        float s = clampf(12 * (log2f(p[S_aim]) - mean), -18, 20);
        semis += s;
        form *= clampf((fabsf(s) + 2) / 9, 0.4f, 1); /* someone who is nearly there already needs a smaller change */
    }
    double g = pow(2, clampf(form, -10, 10) / 12);
    for (int guard = 0; guard < 64; guard++) {
        double P = h->f0 > 0 ? SR / h->f0 : 240, Pm = (HD - 12) / (1.6 + 1 / g), H, step;
        float amp;
        if (h->f0 > 0) {
            float l = mean + semis / 12 + (log2f(h->f0) - mean) * p[S_expr], ft;
            if (p[S_tune] > 0.01f) l += p[S_tune] * ps_tune(powf(2, l), (int)p[S_key], (int)p[S_scale]) / 12;
            l += p[S_vib] * 0.07f * (float)sin(h->vph);
            ft = clampf(powf(2, l), 40, 900);
            step = SR / ft;
            H = (P < Pm ? P : Pm) / g;
            if (h->ts - H >= end) break;
            hv_mark(h, h->ts, P);
            amp = (float)sqrt(g * step / P);
            if (p[S_rough] > 0.01f) { if (h->k++ & 1) amp *= 1 - 0.75f * p[S_rough]; step *= 1 + 0.10f * p[S_rough] * hv_rand(h); }
            hv_lay(h, h->o, h->ts, h->ta, H, g, amp);
        } else {
            step = H = P / g;
            if (h->ts - H >= end) break;
            hv_lay(h, h->o, h->ts, h->ts, H, g, 1);
            h->ta = -1e6 + h->ts;
        }
        h->vph += 2 * PI * 5.6 * step / SR;
        h->ts += step;
    }
    if (h->vph > 2 * PI) h->vph = fmod(h->vph, 2 * PI);
    float br = p[S_breath];
    if (br > 0.01f || h->bg > 1e-4f) for (int guard = 0; guard < 16 && h->tb - 288 < end; guard++, h->tb += 96)
        hv_lay(h, h->br, h->tb, h->tb + 150 * hv_rand(h), 288, g, hv_rand(h) < 0 ? -0.72f : 0.72f); /* the same mouth, but air instead of vocal cords = whisper */
    else h->tb = end + 288;
    float vg = br < 0.5f ? 1 : 2 * (1 - br), hc = 1 - expf(-2 * (float)PI * (br > 0.9f ? 350.f : 1500.f) / SR);
    for (int i = 0; i < BLK; i++) {
        int64_t k = ((int64_t)start + i) & (HSZ - 1);
        float n = h->br[k], y;
        h->bg += 0.002f * (br - h->bg);
        h->bh[0] += hc * (n - h->bh[0]); n -= h->bh[0];
        y = h->o[k] * vg + n * h->bg * 1.3f;
        h->o[k] = h->br[k] = 0;
        if (fabsf(p[S_bright]) > 0.01f) y = bq(&h->hi, 0, bq(&h->lo, 0, y));
        x[i * 2] = x[i * 2 + 1] = y;
    }
}
