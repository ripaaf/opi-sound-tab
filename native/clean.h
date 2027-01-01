/* Cleans the microphone: takes out what the speakers play, keeps voices, and if wanted only yours. 10 ms at a time, in a thread of its own. */
#ifndef OSP_CLEAN_H
#define OSP_CLEAN_H
#include <wchar.h>
#define CLH 480
typedef struct { float aec, iso, strict, whis, me, room; } CleanSet; /* echo, voice isolation and how strict, keep whispers, only my voice, how much of the room stays */
typedef struct Clean Clean;
struct DenoiseState;
Clean *clean_new(void *rnnoise, const wchar_t *folder); /* folder: where the .net files are. Works without them, with RNNoise alone. */
void clean_me(Clean *c, const wchar_t *folder, const float *voice); /* 256 numbers that describe your voice, or NULL. Loads the second network when needed. */
void clean_listen(Clean *c, int on);    /* collect what you say, only while you talk */
int clean_heard(const Clean *c, const float **x); /* how much of it there is, in samples of 48 kHz */
int clean_learn(const wchar_t *folder, const float *x, int n, float *voice); /* 48 kHz sound of your voice -> the 256 numbers */
void clean_hop(Clean *c, const float *mic, const float *ref, float *out, const CleanSet *s);
void clean_fresh(Clean *c); /* forget the last moments */
/* a block of the engine: x stereo, in and out; ref: the speakers. wait: finish the work right here (tests). */
void clean_block(Clean *c, float *x, const float *ref, int n, const CleanSet *s, int wait);
/* 0 which network (0 none, 1 light, 2 full), 1 work per 10 ms in ms, 2 times it came too late, 3 delay in ms, 4 echo removed in dB, 5 somebody talks (0..1), 6 your voice is known, 7 delay of the speakers in ms */
void clean_slow(Clean *c, int again); /* only the small network, until the large one has proven quick enough again */
void clean_stat(const Clean *c, float *o);
#endif
