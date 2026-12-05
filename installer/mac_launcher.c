/* AFO.app's executable (the macOS plan, M4.1). AFO is Python - `python -m app`, as the Start menu's shortcut runs it
   on Windows - and a Mac starts an app by one file in Contents/MacOS, with no arguments of its own. This one runs the
   Python beside it (Contents/MacOS/python, a link to Contents/Resources/python) by that path - so the Mac takes the
   process for AFO.app: its name and icon in the Dock - with `-m app` and its own arguments, in Contents/Resources
   (AFO's code: the shortcut's working folder on Windows). The same process (exec): its exit code is AFO's. An old
   Finder's -psn_ argument is not passed on. Built by installer/build.py (clang, arm64). */
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char *argv[]) {
    char self[PATH_MAX], python[PATH_MAX], resources[PATH_MAX];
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
        snprintf(resources, sizeof resources, "%s/../Resources", self) >= (int)sizeof resources) {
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
    execv(python, args);
    perror(python);
    return 127;
}
