/* Reads every sound and video format that Windows itself can play (AAC, M4A, MP4, WMA, ALAC, AMR, AC-3, MKV, ...), without extra software.
 * Used when the built-in reader does not know a file. Media Foundation is missing on some Windows editions, so it is loaded only when needed. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define INITGUID
#include <windows.h>
#include <stdlib.h>
#include <string.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#define API __declspec(dllexport)

API void osp_free(void *p) { free(p); }
/* Returns interleaved floats, or NULL. info = [rate, channels, frames, Windows error]. Damaged files give everything up to the damage. */
API float *osp_decode(const wchar_t *path, int max_sec, int *info) {
    HRESULT (WINAPI *start)(ULONG, DWORD), (WINAPI *stop)(void), (WINAPI *type)(IMFMediaType **), (WINAPI *open)(LPCWSTR, IMFAttributes *, IMFSourceReader **);
    HMODULE a = LoadLibraryA("mfplat.dll"), b = LoadLibraryA("mfreadwrite.dll");
    memset(info, 0, sizeof(int) * 4);
    info[3] = E_NOTIMPL;
    if (!a || !b) return NULL;
    start = (void *)GetProcAddress(a, "MFStartup"); stop = (void *)GetProcAddress(a, "MFShutdown");
    type = (void *)GetProcAddress(a, "MFCreateMediaType"); open = (void *)GetProcAddress(b, "MFCreateSourceReaderFromURL");
    if (!start || !stop || !type || !open) return NULL;
    int com = SUCCEEDED(CoInitializeEx(NULL, COINIT_MULTITHREADED));
    IMFSourceReader *rd = NULL;
    IMFMediaType *t = NULL, *got = NULL;
    UINT32 rate = 0, ch = 0;
    float *out = NULL;
    size_t n = 0, cap = 0;
    HRESULT r = start(MF_VERSION, MFSTARTUP_LITE);
    int up = SUCCEEDED(r);
    const DWORD S = (DWORD)MF_SOURCE_READER_FIRST_AUDIO_STREAM;
    if (up) r = open(path, NULL, &rd);
    if (SUCCEEDED(r)) r = IMFSourceReader_SetStreamSelection(rd, (DWORD)MF_SOURCE_READER_ALL_STREAMS, FALSE);
    if (SUCCEEDED(r)) r = IMFSourceReader_SetStreamSelection(rd, S, TRUE);
    if (SUCCEEDED(r)) r = type(&t);
    if (SUCCEEDED(r)) r = IMFMediaType_SetGUID(t, &MF_MT_MAJOR_TYPE, &MFMediaType_Audio);
    if (SUCCEEDED(r)) r = IMFMediaType_SetGUID(t, &MF_MT_SUBTYPE, &MFAudioFormat_Float);
    if (SUCCEEDED(r)) r = IMFSourceReader_SetCurrentMediaType(rd, S, NULL, t);
    while (SUCCEEDED(r)) {
        DWORD fl = 0, len = 0;
        IMFSample *s = NULL;
        IMFMediaBuffer *buf = NULL;
        BYTE *p = NULL;
        if (!ch || fl & MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED) {
            r = IMFSourceReader_GetCurrentMediaType(rd, S, &got);
            if (SUCCEEDED(r)) r = IMFMediaType_GetUINT32(got, &MF_MT_AUDIO_SAMPLES_PER_SECOND, &rate);
            if (SUCCEEDED(r)) r = IMFMediaType_GetUINT32(got, &MF_MT_AUDIO_NUM_CHANNELS, &ch);
            if (got) IMFMediaType_Release(got);
            got = NULL;
            if (FAILED(r) || !ch || !rate) break;
        }
        r = IMFSourceReader_ReadSample(rd, S, 0, NULL, &fl, NULL, &s);
        if (FAILED(r)) break;
        if (fl & MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED) { /* some files only tell the real rate after the first piece */
            UINT32 r2 = 0, c2 = 0;
            if (SUCCEEDED(IMFSourceReader_GetCurrentMediaType(rd, S, &got))) {
                IMFMediaType_GetUINT32(got, &MF_MT_AUDIO_SAMPLES_PER_SECOND, &r2); IMFMediaType_GetUINT32(got, &MF_MT_AUDIO_NUM_CHANNELS, &c2);
                IMFMediaType_Release(got);
            }
            got = NULL;
            if (r2 && c2 && (r2 != rate || c2 != ch)) {
                if (n) { if (s) IMFSample_Release(s); break; }
                rate = r2; ch = c2;
            }
        }
        if (s && SUCCEEDED(IMFSample_ConvertToContiguousBuffer(s, &buf)) && SUCCEEDED(IMFMediaBuffer_Lock(buf, &p, NULL, &len))) {
            size_t k = len / sizeof(float);
            if (n + k > cap) {
                size_t c = (n + k) * 3 / 2 + 65536;
                float *q = realloc(out, c * sizeof(float));
                if (q) { out = q; cap = c; } else r = E_OUTOFMEMORY;
            }
            if (SUCCEEDED(r)) { memcpy(out + n, p, k * sizeof(float)); n += k; }
            IMFMediaBuffer_Unlock(buf);
        }
        if (buf) IMFMediaBuffer_Release(buf);
        if (s) IMFSample_Release(s);
        if (fl & (MF_SOURCE_READERF_ENDOFSTREAM | MF_SOURCE_READERF_ERROR) || (max_sec > 0 && n / ch / rate >= (size_t)max_sec)) break;
    }
    if (t) IMFMediaType_Release(t);
    if (rd) IMFSourceReader_Release(rd);
    if (up) stop();
    if (com) CoUninitialize();
    info[3] = SUCCEEDED(r) ? 0 : (int)r;
    if (r == E_OUTOFMEMORY || !n || !ch) { free(out); return NULL; }
    info[0] = (int)rate; info[1] = (int)ch; info[2] = (int)(n / ch);
    return out;
}
