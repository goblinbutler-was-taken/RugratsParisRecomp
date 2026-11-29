/* Setup.exe - GUI for building the natively recompiled game from your own ROM.
 * It runs build.ps1 -NoPrompt (hidden) next to it and shows progress and the log.
 * Launchers can keep calling build.ps1 -NoPrompt directly. */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../runtime/sha1.h"

#define EXPECTED_SHA1 "f4cdc771299e9e6539443a9c9d62d3842877e618"
#define WM_LOGLINE (WM_APP + 1)
#define WM_BUILDDONE (WM_APP + 2)

enum { ID_ROM = 100, ID_BROWSE, ID_BUILD, ID_PLAY, ID_LOG, ID_PROGRESS, ID_STATUS, ID_ROMCHECK };

static HWND hwnd, h_rom, h_check, h_build, h_play, h_log, h_progress, h_status;
static wchar_t base_dir[MAX_PATH];
static HANDLE build_proc;
static bool building;
static HFONT ui_font, mono_font;
static wchar_t auto_rom[MAX_PATH], auto_log[MAX_PATH];

static void set_status(const wchar_t *s) { SetWindowTextW(h_status, s); }

static void log_append(const wchar_t *s)
{
    int len = GetWindowTextLengthW(h_log);
    if (len > 200000) { SetWindowTextW(h_log, L""); len = 0; }
    SendMessageW(h_log, EM_SETSEL, len, len);
    SendMessageW(h_log, EM_REPLACESEL, FALSE, (LPARAM)s);
    SendMessageW(h_log, EM_REPLACESEL, FALSE, (LPARAM)L"\r\n");
}

/* check the chosen ROM's SHA-1 and show the result */
static bool check_rom(void)
{
    wchar_t path[MAX_PATH];
    GetWindowTextW(h_rom, path, MAX_PATH);
    if (!path[0]) { SetWindowTextW(h_check, L"Choose your Rugrats in Paris - The Movie (USA) .gbc dump."); return false; }
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (f == INVALID_HANDLE_VALUE) { SetWindowTextW(h_check, L"✖ File not found."); return false; }
    DWORD size = GetFileSize(f, NULL), got = 0;
    if (size == INVALID_FILE_SIZE || size > 8 * 1024 * 1024) { CloseHandle(f); SetWindowTextW(h_check, L"✖ Not a Game Boy ROM."); return false; }
    uint8_t *buf = malloc(size ? size : 1);
    ReadFile(f, buf, size, &got, NULL);
    CloseHandle(f);
    char sha[41];
    sha1_hex(buf, got, sha);
    free(buf);
    if (!strcmp(sha, EXPECTED_SHA1)) {
        SetWindowTextW(h_check, L"✔ Rugrats in Paris - The Movie (USA) recognised.");
        return true;
    }
    wchar_t msg[160];
    swprintf(msg, 160, L"⚠ Unknown dump (SHA-1 %hs). Only the USA release is supported.", sha);
    SetWindowTextW(h_check, msg);
    return true;   /* allowed, build.ps1 warns too */
}

static void read_ini_rom(void)
{
    wchar_t ini[MAX_PATH], line[MAX_PATH + 8];
    swprintf(ini, MAX_PATH, L"%ls\\build\\RugratsParis.ini", base_dir);
    FILE *f = _wfopen(ini, L"r, ccs=UTF-8");
    if (!f) return;
    while (fgetws(line, MAX_PATH + 8, f)) {
        if (!wcsncmp(line, L"rom=", 4)) {
            line[wcscspn(line, L"\r\n")] = 0;
            SetWindowTextW(h_rom, line + 4);
        }
    }
    fclose(f);
}

static bool exe_built(void)
{
    wchar_t exe[MAX_PATH];
    swprintf(exe, MAX_PATH, L"%ls\\build\\RugratsParis.exe", base_dir);
    return GetFileAttributesW(exe) != INVALID_FILE_ATTRIBUTES;
}

/* ---------------- build process ---------------- */
static HANDLE out_read;

static DWORD WINAPI reader_thread(LPVOID unused)
{
    (void)unused;
    char buf[4096], line[2048];
    size_t n = 0;
    DWORD got;
    while (ReadFile(out_read, buf, sizeof buf, &got, NULL) && got) {
        for (DWORD i = 0; i < got; i++) {
            char ch = buf[i];
            if (ch == '\r') continue;
            if (ch == '\n' || n == sizeof line - 1) {
                line[n] = 0;
                int wl = MultiByteToWideChar(CP_OEMCP, 0, line, -1, NULL, 0);
                wchar_t *w = malloc(wl * sizeof(wchar_t));
                MultiByteToWideChar(CP_OEMCP, 0, line, -1, w, wl);
                PostMessageW(hwnd, WM_LOGLINE, 0, (LPARAM)w);
                n = 0;
            }
            else line[n++] = ch;
        }
    }
    WaitForSingleObject(build_proc, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(build_proc, &code);
    PostMessageW(hwnd, WM_BUILDDONE, code, 0);
    return 0;
}

static void start_build(void)
{
    if (building) return;
    if (!check_rom()) { MessageBoxW(hwnd, L"Choose your ROM first.", L"Setup", MB_ICONINFORMATION); return; }
    wchar_t rom[MAX_PATH], ps[MAX_PATH], cmdline[4 * MAX_PATH];
    GetWindowTextW(h_rom, rom, MAX_PATH);
    GetEnvironmentVariableW(L"SystemRoot", ps, MAX_PATH);
    wcscat(ps, L"\\System32\\WindowsPowerShell\\v1.0\\powershell.exe");
    swprintf(cmdline, 4 * MAX_PATH, L"\"%ls\" -NoProfile -ExecutionPolicy Bypass -File \"%ls\\build.ps1\" -Rom \"%ls\" -NoPrompt",
             ps, base_dir, rom);

    SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, TRUE};
    HANDLE out_write;
    CreatePipe(&out_read, &out_write, &sa, 0);
    SetHandleInformation(out_read, HANDLE_FLAG_INHERIT, 0);
    STARTUPINFOW si = {sizeof si};
    si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    si.hStdOutput = si.hStdError = out_write;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(NULL, cmdline, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, base_dir, &si, &pi)) {
        CloseHandle(out_write); CloseHandle(out_read);
        MessageBoxW(hwnd, L"Could not start PowerShell.", L"Setup", MB_ICONERROR);
        return;
    }
    CloseHandle(out_write);
    CloseHandle(pi.hThread);
    build_proc = pi.hProcess;
    building = true;
    EnableWindow(h_build, FALSE);
    EnableWindow(h_play, FALSE);
    SendMessageW(h_progress, PBM_SETPOS, 0, 0);
    SetWindowTextW(h_log, L"");
    set_status(L"Building… the first build downloads about 300 MB of tools and takes a few minutes.");
    CreateThread(NULL, 0, reader_thread, NULL, 0, NULL);
}

static void on_log_line(wchar_t *w)
{
    static const struct { const wchar_t *tag; int pos; const wchar_t *status; } stages[] = {
        {L"== Locating tools", 5, L"Getting the build tools (first run only)…"},
        {L"downloading", 8, NULL},
        {L"== Configuring", 25, L"Building the tracer…"},
        {L"== Tracing", 40, L"Tracing the game to discover its code…"},
        {L"== Using the shipped", 40, L"Using the shipped code addresses…"},
        {L"== Recompiling", 70, L"Recompiling SM83 machine code to C…"},
        {L"== Building RugratsParis", 80, L"Compiling the native game…"},
        {L"== Verifying", 92, L"Verifying against the interpreter…"},
        {L"== Done", 100, L"Done."},
    };
    for (size_t i = 0; i < sizeof stages / sizeof stages[0]; i++) {
        if (wcsstr(w, stages[i].tag) == w || (stages[i].pos == 8 && wcsstr(w, stages[i].tag))) {
            if ((int)SendMessageW(h_progress, PBM_GETPOS, 0, 0) < stages[i].pos) SendMessageW(h_progress, PBM_SETPOS, stages[i].pos, 0);
            if (stages[i].status) set_status(stages[i].status);
        }
    }
    log_append(w);
    free(w);
}

static void on_build_done(DWORD code)
{
    building = false;
    CloseHandle(build_proc); build_proc = NULL;
    CloseHandle(out_read);
    EnableWindow(h_build, TRUE);
    if (auto_rom[0]) {
        int n = GetWindowTextLengthW(h_log) + 1;
        wchar_t *t = malloc(n * sizeof(wchar_t)); GetWindowTextW(h_log, t, n);
        FILE *f = _wfopen(auto_log, L"w, ccs=UTF-8");
        if (f) { fwprintf(f, L"%ls\nprogress=%d exit=%lu built=%d\n", t, (int)SendMessageW(h_progress, PBM_GETPOS, 0, 0), code, exe_built()); fclose(f); }
        free(t);
        PostQuitMessage(code == 0 && exe_built() ? 0 : 1);
    }
    if (code == 0 && exe_built()) {
        SendMessageW(h_progress, PBM_SETPOS, 100, 0);
        set_status(L"✔ Built: build\\RugratsParis.exe. Press Play.");
        EnableWindow(h_play, TRUE);
        SetWindowTextW(h_build, L"Rebuild");
    }
    else {
        set_status(L"✖ The build failed. The log above says why.");
    }
}

static void play(void)
{
    wchar_t exe[MAX_PATH], dir[MAX_PATH];
    swprintf(exe, MAX_PATH, L"%ls\\build\\RugratsParis.exe", base_dir);
    swprintf(dir, MAX_PATH, L"%ls\\build", base_dir);
    ShellExecuteW(hwnd, L"open", exe, NULL, dir, SW_SHOWNORMAL);
}

static void browse(void)
{
    wchar_t path[MAX_PATH] = L"";
    OPENFILENAMEW ofn = {sizeof ofn};
    ofn.hwndOwner = hwnd;
    ofn.lpstrFilter = L"Game Boy Color ROM (*.gbc;*.gb)\0*.gbc;*.gb\0All files\0*.*\0";
    ofn.lpstrFile = path;
    ofn.nMaxFile = MAX_PATH;
    ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST;
    ofn.lpstrTitle = L"Choose your Rugrats in Paris - The Movie (USA) ROM";
    if (GetOpenFileNameW(&ofn)) { SetWindowTextW(h_rom, path); check_rom(); }
}

static HWND mk(const wchar_t *cls, const wchar_t *text, DWORD style, int x, int y, int w, int h, int id)
{
    HWND c = CreateWindowExW(0, cls, text, WS_CHILD | WS_VISIBLE | style, x, y, w, h, hwnd, (HMENU)(INT_PTR)id, NULL, NULL);
    SendMessageW(c, WM_SETFONT, (WPARAM)ui_font, TRUE);
    return c;
}

static void layout(int W, int H)
{
    MoveWindow(h_rom, 16, 38, W - 140, 26, TRUE);
    MoveWindow(GetDlgItem(hwnd, ID_BROWSE), W - 116, 37, 100, 28, TRUE);
    MoveWindow(h_check, 16, 70, W - 32, 22, TRUE);
    MoveWindow(h_build, 16, 100, 130, 34, TRUE);
    MoveWindow(h_play, 156, 100, 130, 34, TRUE);
    MoveWindow(h_progress, 300, 106, W - 316, 22, TRUE);
    MoveWindow(h_status, 16, 142, W - 32, 22, TRUE);
    MoveWindow(h_log, 16, 170, W - 32, H - 186, TRUE);
}

static LRESULT CALLBACK wndproc(HWND w, UINT msg, WPARAM wp, LPARAM lp)
{
    switch (msg) {
    case WM_CREATE: {
        hwnd = w;
        mk(L"STATIC", L"Your ROM (Rugrats in Paris - The Movie, USA, .gbc). You can also drop it on this window:", 0, 16, 14, 600, 20, 0);
        h_rom = mk(L"EDIT", L"", WS_BORDER | ES_AUTOHSCROLL, 0, 0, 0, 0, ID_ROM);
        mk(L"BUTTON", L"Browse…", BS_PUSHBUTTON, 0, 0, 0, 0, ID_BROWSE);
        h_check = mk(L"STATIC", L"", 0, 0, 0, 0, 0, ID_ROMCHECK);
        h_build = mk(L"BUTTON", exe_built() ? L"Rebuild" : L"Build", BS_DEFPUSHBUTTON, 0, 0, 0, 0, ID_BUILD);
        h_play = mk(L"BUTTON", L"Play", BS_PUSHBUTTON, 0, 0, 0, 0, ID_PLAY);
        h_progress = mk(PROGRESS_CLASSW, L"", 0, 0, 0, 0, 0, ID_PROGRESS);
        h_status = mk(L"STATIC", L"Nothing to install: everything the build needs is downloaded into .tools\\ (SHA-256 checked).", 0, 0, 0, 0, 0, ID_STATUS);
        h_log = mk(L"EDIT", L"", WS_BORDER | WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL, 0, 0, 0, 0, ID_LOG);
        SendMessageW(h_log, WM_SETFONT, (WPARAM)mono_font, TRUE);
        SendMessageW(h_log, EM_SETLIMITTEXT, 0, 0);
        EnableWindow(h_play, exe_built());
        read_ini_rom();
        check_rom();
        DragAcceptFiles(w, TRUE);
        if (auto_rom[0]) { SetWindowTextW(h_rom, auto_rom); check_rom(); PostMessageW(w, WM_COMMAND, ID_BUILD, 0); }
        RECT r; GetClientRect(w, &r); layout(r.right, r.bottom);
        return 0;
    }
    case WM_SIZE: layout(LOWORD(lp), HIWORD(lp)); return 0;
    case WM_GETMINMAXINFO: ((MINMAXINFO *)lp)->ptMinTrackSize.x = 640; ((MINMAXINFO *)lp)->ptMinTrackSize.y = 360; return 0;
    case WM_DROPFILES: {
        wchar_t path[MAX_PATH];
        if (DragQueryFileW((HDROP)wp, 0, path, MAX_PATH)) { SetWindowTextW(h_rom, path); check_rom(); }
        DragFinish((HDROP)wp);
        return 0;
    }
    case WM_COMMAND:
        switch (LOWORD(wp)) {
        case ID_BROWSE: browse(); break;
        case ID_BUILD: start_build(); break;
        case ID_PLAY: play(); break;
        case ID_ROM: if (HIWORD(wp) == EN_KILLFOCUS) check_rom(); break;
        }
        return 0;
    case WM_LOGLINE: on_log_line((wchar_t *)lp); return 0;
    case WM_BUILDDONE: on_build_done((DWORD)wp); return 0;
    case WM_CTLCOLORSTATIC:
        if ((HWND)lp == h_check) {
            wchar_t t[8]; GetWindowTextW(h_check, t, 8);
            SetTextColor((HDC)wp, t[0] == L'✔' ? RGB(0, 128, 0) : t[0] == L'⚠' ? RGB(180, 100, 0) : RGB(170, 0, 0));
            SetBkMode((HDC)wp, TRANSPARENT);
            return (LRESULT)GetSysColorBrush(COLOR_BTNFACE);
        }
        break;
    case WM_CLOSE:
        if (building && MessageBoxW(w, L"A build is running. Stop it and close?", L"Setup", MB_YESNO | MB_ICONQUESTION) != IDYES) return 0;
        if (building && build_proc) TerminateProcess(build_proc, 1);
        DestroyWindow(w);
        return 0;
    case WM_DESTROY: PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(w, msg, wp, lp);
}

/* Setup.exe --prepare <rom>: no window; runs build.ps1 -NoPrompt with its output on our
   stdout and returns its exit code (for launchers such as RecompLauncher). */
static int prepare_mode(const wchar_t *rom)
{
    wchar_t ps[MAX_PATH], cmdline[4 * MAX_PATH];
    GetEnvironmentVariableW(L"SystemRoot", ps, MAX_PATH);
    wcscat(ps, L"\\System32\\WindowsPowerShell\\v1.0\\powershell.exe");
    swprintf(cmdline, 4 * MAX_PATH, L"\"%ls\" -NoProfile -ExecutionPolicy Bypass -File \"%ls\\build.ps1\" -Rom \"%ls\" -NoPrompt",
             ps, base_dir, rom);
    STARTUPINFOW si = {sizeof si};
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE), err = GetStdHandle(STD_ERROR_HANDLE);
    if (out && out != INVALID_HANDLE_VALUE) {
        si.dwFlags |= STARTF_USESTDHANDLES;
        si.hStdOutput = out;
        si.hStdError = (err && err != INVALID_HANDLE_VALUE) ? err : out;
        si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    }
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(NULL, cmdline, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, base_dir, &si, &pi)) return 1;
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess); CloseHandle(pi.hThread);
    return (int)code;
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmd, int show)
{
    (void)prev;
    int argc; wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argc >= 4 && !wcscmp(argv[1], L"--auto")) { wcscpy(auto_rom, argv[2]); wcscpy(auto_log, argv[3]); show = SW_SHOWMINNOACTIVE; }
    (void)cmd;
    SetProcessDPIAware();
    INITCOMMONCONTROLSEX icc = {sizeof icc, ICC_PROGRESS_CLASS | ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&icc);
    GetModuleFileNameW(NULL, base_dir, MAX_PATH);
    *wcsrchr(base_dir, L'\\') = 0;
    wchar_t probe[MAX_PATH];
    swprintf(probe, MAX_PATH, L"%ls\\build.ps1", base_dir);
    if (GetFileAttributesW(probe) == INVALID_FILE_ATTRIBUTES) {
        /* also works when run from build\ inside the repo */
        wchar_t up[MAX_PATH]; wcscpy(up, base_dir);
        wchar_t *s = wcsrchr(up, L'\\');
        if (s) { *s = 0; swprintf(probe, MAX_PATH, L"%ls\\build.ps1", up); if (GetFileAttributesW(probe) != INVALID_FILE_ATTRIBUTES) wcscpy(base_dir, up); }
    }
    if (argc >= 3 && !wcscmp(argv[1], L"--prepare")) return prepare_mode(argv[2]);
    NONCLIENTMETRICSW ncm = {sizeof ncm};
    SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof ncm, &ncm, 0);
    ui_font = CreateFontIndirectW(&ncm.lfMessageFont);
    mono_font = CreateFontW(-14, 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, FIXED_PITCH, L"Consolas");
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = wndproc;
    wc.hInstance = inst;
    wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
    wc.hIcon = LoadIconW(inst, MAKEINTRESOURCEW(1));
    wc.lpszClassName = L"RugratsParisSetup";
    RegisterClassW(&wc);
    CreateWindowExW(0, wc.lpszClassName, L"Rugrats in Paris Recomp - Setup (build the native game from your ROM)",
                    WS_OVERLAPPEDWINDOW, CW_USEDEFAULT, CW_USEDEFAULT, 860, 600, NULL, NULL, inst, NULL);
    ShowWindow(hwnd, show);
    MSG m;
    while (GetMessageW(&m, NULL, 0, 0)) {
        if (!IsDialogMessageW(hwnd, &m)) { TranslateMessage(&m); DispatchMessageW(&m); }
    }
    return (int)m.wParam;
}
