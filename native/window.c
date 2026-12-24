/* The window keeps everything Windows gives it (snapping, shadow, resizing, animations) but loses its title bar.
 * The page draws its own bar in the colours of the look. This runs for every window message, so it lives here and not in Python. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#define API __declspec(dllexport)

static WNDPROC old_proc;
static int border(HWND w) {
    HMODULE u = GetModuleHandleA("user32.dll");
    UINT (WINAPI *dpi)(HWND) = (void *)GetProcAddress(u, "GetDpiForWindow");
    int (WINAPI *metric)(int, UINT) = (void *)GetProcAddress(u, "GetSystemMetricsForDpi");
    if (dpi && metric) return metric(SM_CYSIZEFRAME, dpi(w)) + metric(SM_CXPADDEDBORDER, dpi(w));
    return GetSystemMetrics(SM_CYSIZEFRAME) + GetSystemMetrics(SM_CXPADDEDBORDER);
}
static int parked, hold; /* parked: maximised or minimised */
static LRESULT CALLBACK frame_proc(HWND w, UINT m, WPARAM a, LPARAM b) {
    if (m == WM_WINDOWPOSCHANGED) { /* on the way back .NET adds the height of a title bar that is not there. Windows itself has the right size. */
        int now = IsZoomed(w) || IsIconic(w), back = parked && !now;
        LRESULT x;
        parked = now;
        hold += back;
        x = CallWindowProcW(old_proc, w, m, a, b);
        hold -= back;
        return x;
    }
    if (m == WM_WINDOWPOSCHANGING && hold) ((WINDOWPOS *)b)->flags |= SWP_NOSIZE | SWP_NOMOVE;
    if (m == WM_NCCALCSIZE && a) {
        RECT *r = &((NCCALCSIZE_PARAMS *)b)->rgrc[0];
        LONG top = r->top;
        LRESULT x = CallWindowProcW(old_proc, w, m, a, b);
        if (x) return x;
        r->top = top;
        if (IsZoomed(w)) { /* a maximised window is larger than the screen by its border */
            APPBARDATA d = {sizeof d, 0, 0, 0, {0, 0, 0, 0}, 0};
            r->top += border(w);
            if (SHAppBarMessage(ABM_GETSTATE, &d) & ABS_AUTOHIDE) r->bottom -= 2; /* leave the edge that brings a hidden taskbar back */
        }
        return 0;
    }
    return CallWindowProcW(old_proc, w, m, a, b);
}
API int osp_frame(HWND w) {
    if (!IsWindow(w) || old_proc) return -1;
    old_proc = (WNDPROC)GetWindowLongPtrW(w, GWLP_WNDPROC);
    if (!old_proc || !SetWindowLongPtrW(w, GWLP_WNDPROC, (LONG_PTR)frame_proc)) { old_proc = NULL; return -2; }
    SetWindowPos(w, NULL, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
    return 0;
}
/* 0 minimise, 1 maximise or restore, 2 close, 3 move, 4 resize at the top. Returns 1 while maximised. */
API int osp_window(HWND w, int what) {
    if (!IsWindow(w)) return -1;
    if (what == 0) PostMessageW(w, WM_SYSCOMMAND, SC_MINIMIZE, 0);
    else if (what == 1) PostMessageW(w, WM_SYSCOMMAND, IsZoomed(w) ? SC_RESTORE : SC_MAXIMIZE, 0);
    else if (what == 2) PostMessageW(w, WM_SYSCOMMAND, SC_CLOSE, 0); /* like the usual X. A bare WM_CLOSE comes from other programs and really ends OSP */
    else if (what == 3 || what == 4) { ReleaseCapture(); PostMessageW(w, WM_NCLBUTTONDOWN, what == 3 ? HTCAPTION : HTTOP, 0); }
    return IsZoomed(w) != 0;
}
