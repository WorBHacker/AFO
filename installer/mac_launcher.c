/* AFO.app's executable (the macOS plan, M4.1). AFO is Python - `python -m app`, as the Start menu's shortcut runs it
   on Windows - and a Mac starts an app by one file in Contents/MacOS, with no arguments of its own. This one runs the
   Python beside it (Contents/MacOS/python, a link to Contents/Resources/python) with `-m app` and its own arguments,
   in Contents/Resources (AFO's code: the shortcut's working folder on Windows); its exit code is AFO's. An old
   Finder's -psn_ argument is not passed on. Built by installer/build.py (clang, arm64; LIBPYTHON - the library's
   name).

   Python runs inside this process (M5.4д): the Python's libpython (Contents/Resources/python/lib) is loaded and its
   Py_BytesMain gets the arguments the Python would - by the link's path, so sys.executable is that link and its home
   the Python in Contents/Resources, as before. macOS 26 and later leave an app whose executable exec's into another
   program without its menu-bar icon when LaunchServices started it (the Finder, the Dock, `open`: Apple's forum
   thread 806691, FB21015611) - the launcher did exec before. No libpython there: the Python is exec'd as before, and
   said - AFO works, its icon may be missing from the menu bar. */
#include <dlfcn.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifndef LIBPYTHON
#error "build it with installer/build.py: -DLIBPYTHON=\"libpython3.X.dylib\""
#endif

int main(int argc, char *argv[]) {
    char self[PATH_MAX], python[PATH_MAX], resources[PATH_MAX], library[PATH_MAX];
    uint32_t size = sizeof self;
    if (_NSGetExecutablePath(self, &size) != 0) {
        fputs("AFO: the path of the program is too long\n", stderr);
        return 127;
    }
    char *slash = strrchr(self, '/');
    if (slash == NULL) {
        fprintf(stderr, "AFO: no folder in its path: %s\n", self);
        return 127;
    }
    *slash = '\0'; /* Contents/MacOS */
    if (snprintf(python, sizeof python, "%s/python", self) >= (int)sizeof python ||
        snprintf(resources, sizeof resources, "%s/../Resources", self) >= (int)sizeof resources ||
        snprintf(library, sizeof library, "%s/../Resources/python/lib/%s", self, LIBPYTHON) >= (int)sizeof library) {
        fputs("AFO: the path of the program is too long\n", stderr);
        return 127;
    }
    if (chdir(resources) != 0) {
        perror(resources);
        return 127;
    }
    char **args = calloc((size_t)argc + 3, sizeof *args);
    if (args == NULL) {
        perror("AFO");
        return 127;
    }
    int n = 0;
    args[n++] = python;
    args[n++] = "-m";
    args[n++] = "app";
    for (int i = 1; i < argc; i++) {
        if (strncmp(argv[i], "-psn_", 5) != 0) {
            args[n++] = argv[i];
        }
    }
    args[n] = NULL;
    /* global: Python's own modules (.so) take its functions from the library loaded here */
    void *libpython = dlopen(library, RTLD_NOW | RTLD_GLOBAL);
    int (*bytes_main)(int, char **) = NULL;
    if (libpython != NULL) {
        bytes_main = (int (*)(int, char **))dlsym(libpython, "Py_BytesMain");
    }
    if (bytes_main != NULL) {
        return bytes_main(n, args);
    }
    fprintf(stderr, "AFO: %s - Python runs as a program of its own: AFO works, its icon may be missing from the menu "
                    "bar\n", libpython == NULL ? dlerror() : "no Py_BytesMain in libpython");
    execv(python, args);
    perror(python);
    return 127;
}
