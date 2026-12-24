/* The steps of a .net file. Included by net.c twice: for every processor (4 numbers at a time) and for those with AVX2 (8 at a time). */
typedef float V __attribute__((vector_size(VL * 4), aligned(4)));
typedef int32_t VI __attribute__((vector_size(VL * 4), aligned(4)));
#define LD(p) (*(const V *)(p))
#define ST(p, v) (*(V *)(p) = (v))
#define EACH(i) for (int i = 0; i < VL; i++)
static inline V N(all)(float x) { V v; EACH(i) v[i] = x; return v; }
static inline V N(pick)(VI m, V a, V b) { return (V)(((VI)a & m) | ((VI)b & ~m)); }
static inline V N(vexp)(V x) {
    const V hi = N(all)(88.f), lo = N(all)(-87.f);
    x = N(pick)((VI)(x > hi), hi, x); x = N(pick)((VI)(x < lo), lo, x);
    V t = x * 1.44269504088896341f + 12582912.f, n = t - 12582912.f; /* rounds to whole numbers */
    V r = x - n * 0.693145751953125f - n * 1.42860682030941723e-6f;
    V p = N(all)(1.9875691500e-4f);
    p = p * r + 1.3981999507e-3f; p = p * r + 8.3334519073e-3f; p = p * r + 4.1665795894e-2f; p = p * r + 1.6666665459e-1f; p = p * r + 5.0000001201e-1f;
    p = p * r * r + r + 1.f;
    return p * (V)((((VI)t - 0x4B400000) + 127) << 23);
}
static inline V N(vsig)(V x) { return 1.f / (1.f + N(vexp)(-x)); }
static inline V N(vtanh)(V x) {
    const VI sgn = (VI)N(all)(-0.f);
    V a = (V)((VI)x & ~sgn), z = x * x;
    V p = N(all)(-5.70498872745e-3f);
    p = p * z + 2.06390887954e-2f; p = p * z - 5.37397155531e-2f; p = p * z + 1.33314422036e-1f; p = p * z - 3.33332819422e-1f;
    p = p * z * x + x;
    V q = 1.f - 2.f / (N(vexp)(a + a) + 1.f);
    return N(pick)((VI)(a < 0.625f), p, (V)((VI)q | ((VI)x & sgn)));
}
static inline V N(vlog)(V x) {
    VI i = (VI)x - 0x3f2aaaab, e = i >> 23;
    V m = (V)((i & 0x7fffff) + 0x3f2aaaab) - 1.f, k; EACH(j) k[j] = (float)e[j];
    V p = N(all)(7.0376836292e-2f), z = m * m;
    p = p * m - 1.1514610310e-1f; p = p * m + 1.1676998740e-1f; p = p * m - 1.2420140846e-1f; p = p * m + 1.4249322787e-1f; p = p * m - 1.6668057665e-1f; p = p * m + 2.0000714765e-1f; p = p * m - 2.4999993993e-1f; p = p * m + 3.3333331174e-1f;
    return k * 0.693359375f + (m + (p * m * z - 0.5f * z - k * 2.12194440e-4f));
}
static inline V N(vabs)(V x) { return (V)((VI)x & 0x7fffffff); }

/* y = x * w + b for several rows. w is stored in columns of 16 outputs, which is how the processor likes to read it. */
#define P 16
#if VL == 8
#define SUMS(r) V r##0 = LD(b), r##1 = LD(b + VL)
#define ZERO(r) V r##0 = N(all)(0), r##1 = r##0
#define PLUS(r, u, q) r##0 += (u) * LD(q); r##1 += (u) * LD((q) + VL)
#define JOIN(r, s) r##0 += s##0; r##1 += s##1
#define PUT(y, r) ST(y, r##0); ST((y) + VL, r##1)
#else
#define SUMS(r) V r##0 = LD(b), r##1 = LD(b + VL), r##2 = LD(b + 2 * VL), r##3 = LD(b + 3 * VL)
#define ZERO(r) V r##0 = N(all)(0), r##1 = r##0, r##2 = r##0, r##3 = r##0
#define PLUS(r, u, q) r##0 += (u) * LD(q); r##1 += (u) * LD((q) + VL); r##2 += (u) * LD((q) + 2 * VL); r##3 += (u) * LD((q) + 3 * VL)
#define JOIN(r, s) r##0 += s##0; r##1 += s##1; r##2 += s##2; r##3 += s##3
#define PUT(y, r) ST(y, r##0); ST((y) + VL, r##1); ST((y) + 2 * VL, r##2); ST((y) + 3 * VL, r##3)
#endif
static inline void N(rows4)(const float *x, int sx, const float *w, const float *b, float *y, int sy, int in) {
    const float *x1 = x + sx, *x2 = x1 + sx, *x3 = x2 + sx;
    SUMS(a); SUMS(c); SUMS(e); SUMS(g);
#if VL == 8
    for (int i = 0; i < in; i++, w += P) {
        V q = LD(w), z = LD(w + VL), u = N(all)(x[i]);
        a0 += u * q; a1 += u * z; u = N(all)(x1[i]); c0 += u * q; c1 += u * z;
        u = N(all)(x2[i]); e0 += u * q; e1 += u * z; u = N(all)(x3[i]); g0 += u * q; g1 += u * z;
    }
#else
    for (int i = 0; i < in; i++, w += P) {
        V u = N(all)(x[i]); PLUS(a, u, w); u = N(all)(x1[i]); PLUS(c, u, w);
        u = N(all)(x2[i]); PLUS(e, u, w); u = N(all)(x3[i]); PLUS(g, u, w);
    }
#endif
    PUT(y, a); PUT(y + sy, c); PUT(y + 2 * sy, e); PUT(y + 3 * sy, g);
}
static inline void N(rows1)(const float *x, const float *w, const float *b, float *y, int in) {
    SUMS(a); ZERO(c); ZERO(e); ZERO(g); int i = 0; /* four sums, because each has to wait for the one before it */
    for (; i + 4 <= in; i += 4, w += 4 * P) {
        V u = N(all)(x[i]); PLUS(a, u, w); u = N(all)(x[i + 1]); PLUS(c, u, w + P);
        u = N(all)(x[i + 2]); PLUS(e, u, w + 2 * P); u = N(all)(x[i + 3]); PLUS(g, u, w + 3 * P);
    }
    for (; i < in; i++, w += P) { V u = N(all)(x[i]); PLUS(a, u, w); }
    JOIN(a, c); JOIN(e, g); JOIN(a, e); PUT(y, a);
}
static float N(dot)(const float *a, const float *b, int n) {
    V s[4]; int i = 0; float r = 0;
    for (int k = 0; k < 4; k++) s[k] = N(all)(0);
    for (; i + 4 * VL <= n; i += 4 * VL) for (int k = 0; k < 4; k++) s[k] += LD(a + i + k * VL) * LD(b + i + k * VL);
    for (; i + VL <= n; i += VL) s[0] += LD(a + i) * LD(b + i);
    s[0] += s[1] + s[2] + s[3];
    EACH(k) r += s[0][k];
    for (; i < n; i++) r += a[i] * b[i];
    return r;
}
static void N(dense)(const float *x, const float *w, const float *b, float *y, int rows, int in, int out, int sx) {
    float t[4 * P];
    int r = 0;
    for (; r + 4 <= rows; r += 4) { /* a few rows with all outputs, so x and y stay close by */
        const float *q = w;
        for (int o = 0; o < out; o += P, q += (size_t)in * P) {
            float *d = y + (size_t)r * out + o;
            if (out - o >= P) N(rows4)(x + (size_t)r * sx, sx, q, b + o, d, out, in);
            else { N(rows4)(x + (size_t)r * sx, sx, q, b + o, t, P, in); for (int k = 0; k < 4; k++) memcpy(d + (size_t)k * out, t + k * P, (size_t)(out - o) * 4); }
        }
    }
    for (; r < rows; r++) {
        const float *q = w;
        for (int o = 0; o < out; o += P, q += (size_t)in * P) {
            float *d = y + (size_t)r * out + o;
            if (out - o >= P) N(rows1)(x + (size_t)r * sx, q, b + o, d, in);
            else { N(rows1)(x + (size_t)r * sx, q, b + o, t, in); memcpy(d, t, (size_t)(out - o) * 4); }
        }
    }
}
/* The same with a matrix in 8 bits: a quarter of the memory has to pass by, which is what takes the time when it is large. */
#if VL == 8
#define LD8(p) ((V)_mm256_cvtepi32_ps(_mm256_cvtepi8_epi32(_mm_loadl_epi64((const __m128i *)(p)))))
#endif
static void N(dense8)(const float *x, const signed char *w, const float *b, float *y, int rows, int in, int out, int sx) {
    float t[P];
    for (int r = 0; r < rows; r++, x += sx, y += out) {
        const signed char *q = w;
        for (int o = 0; o < out; o += P) {
            float *d = out - o >= P ? y + o : t; int i = 0;
#if VL == 8
            V a0 = LD(b + o), a1 = LD(b + o + VL), c0 = N(all)(0), c1 = c0, e0 = c0, e1 = c0, g0 = c0, g1 = c0;
            for (; i + 4 <= in; i += 4, q += 4 * P) {
                V u = N(all)(x[i]); a0 += u * LD8(q); a1 += u * LD8(q + VL); u = N(all)(x[i + 1]); c0 += u * LD8(q + P); c1 += u * LD8(q + P + VL);
                u = N(all)(x[i + 2]); e0 += u * LD8(q + 2 * P); e1 += u * LD8(q + 2 * P + VL); u = N(all)(x[i + 3]); g0 += u * LD8(q + 3 * P); g1 += u * LD8(q + 3 * P + VL);
            }
            for (; i < in; i++, q += P) { V u = N(all)(x[i]); a0 += u * LD8(q); a1 += u * LD8(q + VL); }
            ST(d, a0 + c0 + e0 + g0); ST(d + VL, a1 + c1 + e1 + g1);
#else
            for (int k = 0; k < P; k++) t[k] = b[o + k];
            for (; i < in; i++, q += P) { float u = x[i]; for (int k = 0; k < P; k++) t[k] += u * q[k]; }
            if (d != t) memcpy(d, t, sizeof t);
#endif
            if (d == t) memcpy(y + o, t, (size_t)(out - o) * 4);
        }
    }
}
#define MAP(name, expr) static void N(name)(const float *x, float *y, int n, float lo, float hi) { \
    (void)lo; (void)hi; int i = 0; \
    for (; i + VL <= n; i += VL) { V v = LD(x + i); ST(y + i, expr); } \
    if (i < n) { float t[VL] = {0}; memcpy(t, x + i, (n - i) * 4); V v = LD(t); ST(t, expr); memcpy(y + i, t, (n - i) * 4); } }
MAP(m_relu, N(pick)((VI)(v > 0.f), v, N(all)(0)))
MAP(m_sig, N(vsig)(v))
MAP(m_tanh, N(vtanh)(v))
MAP(m_log, N(vlog)(v))
MAP(m_sqr, v * v)
MAP(m_exp, N(vexp)(v))
static inline V N(verf)(V x) { /* error below 0.0000003 */
    V a = N(vabs)(x), t = 1.f / (1.f + 0.3275911f * a), q = N(all)(1.061405429f);
    q = q * t - 1.453152027f; q = q * t + 1.421413741f; q = q * t - 0.284496736f; q = q * t + 0.254829592f;
    q = 1.f - q * t * N(vexp)(-a * a);
    return (V)((VI)q | ((VI)x & (VI)N(all)(-0.f)));
}
MAP(m_erf, N(verf)(v))
MAP(m_clip, N(pick)((VI)(v < lo), N(all)(lo), N(pick)((VI)(v > hi), N(all)(hi), v)))

/* innermost loop of anything with strides */
static void N(line)(int op, float *d, const float *a, const float *b, int n, int sd, int sa, int sb) {
    int i = 0;
#define GO(E1) \
    if (sd == 1 && sa == 1 && sb == 1) for (; i + VL <= n; i += VL) { V x = LD(a + i), y = LD(b + i); ST(d + i, E1); } \
    else if (sd == 1 && sa == 1 && sb == 0) { V y = N(all)(*b); for (; i + VL <= n; i += VL) { V x = LD(a + i); ST(d + i, E1); } } \
    else if (sd == 1 && sa == 0 && sb == 1) { V x = N(all)(*a); for (; i + VL <= n; i += VL) { V y = LD(b + i); ST(d + i, E1); } } \
    for (; i < n; i++) { float x = a[(ptrdiff_t)i * sa], y = b[(ptrdiff_t)i * sb]; d[(ptrdiff_t)i * sd] = E1; }
    switch (op) {
    case O_COPY:
        if (sd == 1 && sa == 1) memcpy(d, a, (size_t)n * 4);
        else if (sd == 1) for (; i < n; i++) d[i] = a[(ptrdiff_t)i * sa];
        else for (; i < n; i++) d[(ptrdiff_t)i * sd] = a[(ptrdiff_t)i * sa];
        break;
    case O_ADD: GO(x + y) break;
    case O_SUB: GO(x - y) break;
    case O_MUL: GO(x * y) break;
    case O_DIV: GO(x / y) break;
    case O_POW: for (; i < n; i++) d[(ptrdiff_t)i * sd] = powf(a[(ptrdiff_t)i * sa], b[(ptrdiff_t)i * sb]); break;
    case O_ACC:
        if (sd == 0) { float s = 0; if (sa == 1) { V t = N(all)(0); for (; i + VL <= n; i += VL) t += LD(a + i); EACH(k) s += t[k]; } for (; i < n; i++) s += a[(ptrdiff_t)i * sa]; *d += s; }
        else if (sd == 1 && sa == 1) { for (; i + VL <= n; i += VL) ST(d + i, LD(d + i) + LD(a + i)); for (; i < n; i++) d[i] += a[i]; }
        else for (; i < n; i++) d[(ptrdiff_t)i * sd] += a[(ptrdiff_t)i * sa];
    }
#undef GO
}
static void N(nd)(int op, float *d, const float *a, const float *b, const int32_t *q, int k) { /* q: per axis size, steps of d, a and b */
    if (k == 1) { N(line)(op, d, a, b, q[0], q[1], q[2], q[3]); return; }
    for (int i = 0; i < q[0]; i++) N(nd)(op, d + (ptrdiff_t)i * q[1], a + (ptrdiff_t)i * q[2], b + (ptrdiff_t)i * q[3], q + 4, k - 1);
}

static void N(step)(Net *n, const int32_t *p) {
    float *m = n->m, *d = m + p[2];
    const float *a = m + p[3];
    float t[4 * 512] __attribute__((aligned(64)));
    switch (p[0]) {
    case O_COPY: case O_ACC: N(nd)(p[0], d, a, a, p + 5, p[4]); break;
    case O_ADD: case O_SUB: case O_MUL: case O_DIV: case O_POW: N(nd)(p[0], d, a, m + p[4], p + 6, p[5]); break;
    case O_FILL: { float v; memcpy(&v, &p[4], 4); for (int i = 0; i < p[3]; i++) d[i] = v; break; }
    case O_RELU: N(m_relu)(a, d, p[4], 0, 0); break;
    case O_SIGMOID: N(m_sig)(a, d, p[4], 0, 0); break;
    case O_TANH: N(m_tanh)(a, d, p[4], 0, 0); break;
    case O_LOG: N(m_log)(a, d, p[4], 0, 0); break;
    case O_SQR: N(m_sqr)(a, d, p[4], 0, 0); break;
    case O_EXP: N(m_exp)(a, d, p[4], 0, 0); break;
    case O_SQRT: for (int i = 0; i < p[4]; i++) d[i] = sqrtf(a[i]); break;
    case O_ERF: N(m_erf)(a, d, p[4], 0, 0); break;
    case O_CLIP: { float lo, hi; memcpy(&lo, &p[5], 4); memcpy(&hi, &p[6], 4); N(m_clip)(a, d, p[4], lo, hi); break; }
    case O_DENSE: /* x, w, b | rows, in, out, step of x */
        if (p[8] < 4) { for (int r = 0; r < p[6]; r++) for (int o = 0; o < p[8]; o++) d[(size_t)r * p[8] + o] = m[p[5] + o] + N(dot)(a + (ptrdiff_t)r * p[9], n->pk + p[4] + (size_t)o * p[7], p[7]); }
        else if (p[4] < 0) N(dense8)(a, (signed char *)(n->pk + ~p[4]), n->pk + p[5], d, p[6], p[7], p[8], p[9]);
        else N(dense)(a, n->pk + p[4], n->pk + p[5], d, p[6], p[7], p[8], p[9]);
        break;
    case O_DEPTH: { /* rows, columns, columns of x, channels, filter, step */
        const float *w = m + p[4], *b = m + p[5]; int C = p[9], K = p[10], s = p[11];
        for (int h = 0; h < p[6]; h++) for (int i = 0; i < p[7]; i++) {
            const float *x = a + ((size_t)h * p[8] + (size_t)i * s) * C; float *y = d + ((size_t)h * p[7] + i) * C; int c = 0;
            for (; c + VL <= C; c += VL) { V v = LD(b + c); for (int k = 0; k < K; k++) v += LD(x + (size_t)k * C + c) * LD(w + (size_t)k * C + c); ST(y + c, v); }
            for (; c < C; c++) { float v = b[c]; for (int k = 0; k < K; k++) v += x[(size_t)k * C + c] * w[(size_t)k * C + c]; y[c] = v; }
        }
        break; }
    case O_GRU: { /* Y, last | x, w, r, wb, rb, h | T, I, H, step of x, step of Y, backwards */
        float *last = m + p[3], *h = m + p[9]; const float *x = m + p[4]; int T = p[10], I = p[11], H = p[12];
        float *rh = t, *all = n->tmp;
        for (int k = 0; k < T; k += p[13] == I ? T : 1) N(dense)(x + (ptrdiff_t)k * p[13], n->pk + p[5], n->pk + p[7], all + k * 3 * H, p[13] == I ? T : 1, I, 3 * H, I);
        for (int s = 0; s < T; s++) {
            int q = p[15] ? T - 1 - s : s; float *y = d + (ptrdiff_t)q * p[14];
            const float *wx = all + q * 3 * H;
            N(dense)(h, n->pk + p[6], n->pk + p[8], rh, 1, H, 3 * H, H);
            for (int i = 0; i < H; i += VL) {
                V z = N(vsig)(LD(wx + i) + LD(rh + i)), r = N(vsig)(LD(wx + H + i) + LD(rh + H + i)), c = N(vtanh)(LD(wx + 2 * H + i) + r * LD(rh + 2 * H + i));
                ST(h + i, c + z * (LD(h + i) - c));
            }
            memcpy(y, h, (size_t)H * 4);
        }
        if (last != h) memcpy(last, h, (size_t)H * 4);
        break; }
    case O_LSTM: { /* Y, last | x, w, r, b, h, c | T, I, H, step of x, step of Y, backwards */
        float *last = m + p[3], *h = m + p[8], *c = m + p[9]; const float *x = m + p[4]; int T = p[10], I = p[11], H = p[12];
        float *all = n->tmp;
        for (int k = 0; k < T; k += p[13] == I ? T : 1) N(dense)(x + (ptrdiff_t)k * p[13], n->pk + p[5], n->pk + p[7], all + k * 4 * H, p[13] == I ? T : 1, I, 4 * H, I);
        for (int s = 0; s < T; s++) {
            int q = p[15] ? T - 1 - s : s; float *y = d + (ptrdiff_t)q * p[14];
            const float *wx = all + q * 4 * H;
            N(dense)(h, n->pk + p[6], n->zero, t, 1, H, 4 * H, H);
            for (int i = 0; i < H; i += VL) {
#define G(k) (LD(wx + (k) * H + i) + LD(t + (k) * H + i))
                V k = N(vsig)(G(2)) * LD(c + i) + N(vsig)(G(0)) * N(vtanh)(G(3));
                ST(h + i, N(vsig)(G(1)) * N(vtanh)(k)); ST(c + i, k);
#undef G
            }
            memcpy(y, h, (size_t)H * 4);
        }
        if (last != h) memcpy(last, h, (size_t)H * 4);
        break; }
    case O_DOT: { /* x, y | M, K, N, step of x, step of y */
        const float *b = m + p[4];
        for (int i = 0; i < p[5]; i++) for (int j = 0; j < p[7]; j++) *d++ = N(dot)(a + (ptrdiff_t)i * p[8], b + (ptrdiff_t)j * p[9], p[6]);
        break; }
    case O_MIX: { /* every row of y counts as much as x says */
        const float *b = m + p[4]; int K = p[6], C = p[7];
        for (int i = 0; i < p[5]; i++, d += C) {
            const float *x = a + (ptrdiff_t)i * p[8]; int k = 0;
            memset(d, 0, (size_t)C * 4);
            for (; k + 4 <= K; k += 4) {
                const float *r = b + (ptrdiff_t)k * p[9]; ptrdiff_t s = p[9]; int c = 0;
                if (fabsf(x[k]) + fabsf(x[k + 1]) + fabsf(x[k + 2]) + fabsf(x[k + 3]) < 1e-9f) continue;
                V x0 = N(all)(x[k]), x1 = N(all)(x[k + 1]), x2 = N(all)(x[k + 2]), x3 = N(all)(x[k + 3]);
                for (; c + VL <= C; c += VL) ST(d + c, LD(d + c) + x0 * LD(r + c) + x1 * LD(r + s + c) + x2 * LD(r + 2 * s + c) + x3 * LD(r + 3 * s + c));
                for (; c < C; c++) d[c] += x[k] * r[c] + x[k + 1] * r[s + c] + x[k + 2] * r[2 * s + c] + x[k + 3] * r[3 * s + c];
            }
            for (; k < K; k++) { const float *r = b + (ptrdiff_t)k * p[9]; for (int c = 0; c < C; c++) d[c] += x[k] * r[c]; }
        }
        break; }
    case O_TAKE: for (int i = 0; i < p[4]; i++) d[i] = a[p[5 + i]]; break;
    case O_NORM: { /* x, scale, offset | rows, n, tiny */
        const float *s = m + p[4], *b = m + p[5]; int C = p[7]; float tiny; memcpy(&tiny, &p[8], 4);
        for (int r = 0; r < p[6]; r++, a += C, d += C) {
            float u = 0, v = 0; for (int i = 0; i < C; i++) u += a[i]; u /= C;
            for (int i = 0; i < C; i++) v += (a[i] - u) * (a[i] - u);
            v = 1 / sqrtf(v / C + tiny);
            for (int i = 0; i < C; i++) d[i] = (a[i] - u) * v * s[i] + b[i];
        }
        break; }
    case O_SOFTMAX: { int C = p[5];
        for (int r = 0; r < p[4]; r++, a += C, d += C) {
            float top = a[0], sum = 0; int i;
            for (i = 1; i < C; i++) if (a[i] > top) top = a[i];
            for (i = 0; i + VL <= C; i += VL) ST(d + i, N(vexp)(LD(a + i) - top));
            for (; i < C; i++) d[i] = a[i] - top < -87 ? 0 : expf(a[i] - top);
            for (i = 0; i < C; i++) sum += d[i];
            sum = 1 / sum; for (i = 0; i < C; i++) d[i] *= sum;
        }
        break; }
    }
}
#undef P
#undef LD8
#undef SUMS
#undef ZERO
#undef PLUS
#undef JOIN
#undef PUT
#undef LD
#undef ST
#undef EACH
#undef MAP
#undef V
#undef VI
