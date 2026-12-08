/* PhotoLibre.app: avvio nativo di main.py (ripreso dal launcher di ChartLibre).
 *
 * macOS dà a un'app l'aspetto attuale solo se il suo eseguibile è compilato con un SDK
 * recente; questo programma carica libpython con dlopen e chiama Py_BytesMain nel proprio
 * processo. Usa .python se l'installazione lì è completa (PHOTOLIBRE_READY), altrimenti
 * il .venv del progetto con la libpython del Python da cui è stato creato (pyvenv.cfg).
 * Se non trova libpython esegue python3.
 *
 * Compilato da tools/make_launcher.py (clang, Command Line Tools).
 */
#include <dlfcn.h>
#include <glob.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define ROOT_LEVELS 4 /* cartella/PhotoLibre.app/Contents/MacOS/x */

typedef int (*py_main_t)(int, char **);

static void up(char *path, int levels) {
    while (levels-- > 0) {
        char *slash = strrchr(path, '/');
        if (slash == NULL) return;
        *slash = '\0';
    }
}

int main(int argc, char **argv) {
    char exe[PATH_MAX], root[PATH_MAX], runtime[PATH_MAX], python[PATH_MAX], script[PATH_MAX];
    char ready[PATH_MAX], pattern[PATH_MAX];
    uint32_t size = sizeof exe;
    if (_NSGetExecutablePath(exe, &size) != 0 || realpath(exe, root) == NULL) return 1;
    up(root, ROOT_LEVELS);
    snprintf(runtime, sizeof runtime, "%s/.python", root);
    snprintf(python, sizeof python, "%s/bin/python3", runtime);
    snprintf(ready, sizeof ready, "%s/PHOTOLIBRE_READY", runtime);
    snprintf(script, sizeof script, "%s/main.py", root);

    char **args = calloc((size_t)argc + 2, sizeof *args);
    if (args == NULL) return 1;
    args[0] = argv[0];
    args[1] = script;
    for (int index = 1; index < argc; ++index) args[index + 1] = argv[index];

    int venv = 0;
    if (access(ready, F_OK) != 0) {
        char config[PATH_MAX], line[PATH_MAX];
        snprintf(config, sizeof config, "%s/.venv/pyvenv.cfg", root);
        FILE *file = fopen(config, "r");
        while (file != NULL && fgets(line, sizeof line, file) != NULL) {
            if (strncmp(line, "home = ", 7) != 0) continue;
            line[strcspn(line, "\r\n")] = '\0';
            snprintf(runtime, sizeof runtime, "%s", line + 7);
            up(runtime, 1); /* .../Versions/3.15/bin -> .../Versions/3.15 */
            snprintf(python, sizeof python, "%s/.venv/bin/python3", root);
            venv = 1;
            break;
        }
        if (file != NULL) fclose(file);
    }

    snprintf(pattern, sizeof pattern, "%s/lib/libpython3.*.dylib", runtime);
    glob_t found;
    if (glob(pattern, 0, NULL, &found) == 0 && found.gl_pathc > 0) {
        void *library = dlopen(found.gl_pathv[found.gl_pathc - 1], RTLD_NOW | RTLD_GLOBAL);
        py_main_t py_main = library ? (py_main_t)dlsym(library, "Py_BytesMain") : NULL;
        if (py_main != NULL) {
            if (venv) unsetenv("PYTHONHOME"); /* Python lo legge da pyvenv.cfg */
            else setenv("PYTHONHOME", runtime, 1);
            /* sys.executable deve essere Python, non di nuovo questa app */
            setenv("PYTHONEXECUTABLE", python, 1);
            return py_main(argc + 1, args);
        }
    }
    args[0] = python;
    execv(python, args);
    perror("PhotoLibre: cannot start Python");
    return 1;
}
