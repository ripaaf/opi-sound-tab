/* Takes what the speakers play out of the microphone.
 * A Kalman filter in the frequency domain learns the way from speaker to microphone (Enzner and Vary 2006, partitioned as in Kuech et al. 2014).
 * What it cannot model, for example a speaker that distorts, is estimated from how much is usually left over, and turned down for each frequency. */
#ifndef OSP_ECHO_H
#define OSP_ECHO_H
#define ECB 480             /* 10 ms */
#define ECF (ECB + 1)
#define ECP 20              /* 200 ms of room */
#define ECH 80              /* the last 800 ms of the speakers, for slow ones such as Bluetooth */
typedef struct { float re, im; } Ec;
typedef struct Echo Echo;
Echo *echo_new(void);
void echo_reset(Echo *e);
void echo_free(Echo *e);
/* mic -> out without the linear echo. gain: what is left to do for each frequency (0..1) of the window that ends with this block. */
void echo_run(Echo *e, const float *mic, const float *ref, float *out, float *gain);
/* 0: only echo or nothing, 1: somebody talks here. And how much louder the echo was, in dB. */
float echo_near(const Echo *e);
float echo_gone(const Echo *e);
int echo_playing(const Echo *e); /* the speakers make a sound, and the microphone really hears it */
int echo_delay(const Echo *e); /* in blocks */
/* real spectra of 960 numbers, two at a time */
void ec_fft2(const float *a, const float *b, Ec *A, Ec *B);
void ec_ifft2(const Ec *A, const Ec *B, float *a, float *b);
#endif
