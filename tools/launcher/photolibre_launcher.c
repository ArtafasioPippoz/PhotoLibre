/* PhotoLibre.exe: il launcher per Windows (tools/make_launcher.py lo compila).
 *
 * Sta nella cartella di PhotoLibre:
 *   - se .python è completo (PHOTOLIBRE_READY) avvia .python\pythonw.exe main.py,
 *     senza finestra di console;
 *   - altrimenti, se c'è un .venv di Windows, usa quello;
 *   - altrimenti esegue PhotoLibre.bat in una console, che scarica Python,
 *     installa le librerie e avvia il programma.
 */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>

#define BUF 4096
#define TITLE L"PhotoLibre"

static void fail(const wchar_t *what) { MessageBoxW(NULL, what, TITLE, MB_OK | MB_ICONERROR); }

static int exists(const wchar_t *path) {
    DWORD attributes = GetFileAttributesW(path);
    return attributes != INVALID_FILE_ATTRIBUTES && !(attributes & FILE_ATTRIBUTE_DIRECTORY);
}

/* out = a + b + c + d + e; 0 se non ci sta in size caratteri. */
static int join(wchar_t *out, int size, const wchar_t *a, const wchar_t *b,
                const wchar_t *c, const wchar_t *d, const wchar_t *e) {
    const wchar_t *parts[5] = {a, b, c, d, e};
    int used = 0;
    for (int i = 0; i < 5; ++i) {
        if (!parts[i]) continue;
        int n = lstrlenW(parts[i]);
        if (used + n >= size) return 0;
        lstrcpyW(out + used, parts[i]);
        used += n;
    }
    out[used] = L'\0';
    return 1;
}

static int run(wchar_t *command, const wchar_t *folder, DWORD flags) {
    STARTUPINFOW startup;
    PROCESS_INFORMATION process;
    ZeroMemory(&startup, sizeof(startup));
    startup.cb = sizeof(startup);
    ZeroMemory(&process, sizeof(process));
    if (!CreateProcessW(NULL, command, NULL, NULL, FALSE, flags, NULL, folder, &startup, &process))
        return 0;
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 1;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR arguments, int show) {
    (void)instance; (void)previous; (void)arguments; (void)show;

    wchar_t folder[BUF], ready[BUF], runtime[BUF], pythonw[BUF], script[BUF], batch[BUF];
    wchar_t command[BUF * 3];
    DWORD length = GetModuleFileNameW(NULL, folder, BUF);
    if (length == 0 || length >= BUF) {
        fail(L"PhotoLibre cannot find its own folder.");
        return 1;
    }
    wchar_t *end = folder + wcslen(folder);
    while (end > folder && *end != L'\\') --end;
    *end = L'\0';

    if (!join(ready, BUF, folder, L"\\.python\\PHOTOLIBRE_READY", NULL, NULL, NULL)
        || !join(runtime, BUF, folder, L"\\.python\\pythonw.exe", NULL, NULL, NULL)
        || !join(pythonw, BUF, folder, L"\\.venv\\Scripts\\pythonw.exe", NULL, NULL, NULL)
        || !join(script, BUF, folder, L"\\main.py", NULL, NULL, NULL)
        || !join(batch, BUF, folder, L"\\PhotoLibre.bat", NULL, NULL, NULL)) {
        fail(L"The path of the PhotoLibre folder is too long.");
        return 1;
    }
    const wchar_t *python = NULL;
    if (exists(ready) && exists(runtime)) python = runtime;
    else if (exists(pythonw)) python = pythonw;
    if (python) {
        if (!join(command, BUF * 3, L"\"", python, L"\" \"", script, L"\"")
            || !run(command, folder, 0)) {
            fail(L"PhotoLibre cannot start Python.\n\n"
                 L"Delete the .python folder (or .venv) and open PhotoLibre again.");
            return 1;
        }
        return 0;
    }
    if (!exists(batch)) {
        fail(L"PhotoLibre.bat is missing from the PhotoLibre folder.");
        return 1;
    }
    if (!join(command, BUF * 3, L"cmd.exe /c \"\"", batch, L"\"\"", NULL, NULL)
        || !run(command, folder, CREATE_NEW_CONSOLE)) {
        fail(L"PhotoLibre cannot start the installation (PhotoLibre.bat).");
        return 1;
    }
    return 0;
}
