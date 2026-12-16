// SOURCES:
// The package must install the shell trap and its helper alongside, not as,
// compiled tools.
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

static void check_installed(const char *out, const char *name) {
    char path[1024], origin[256];
    snprintf(path, sizeof path, "%s/diag-target/usr/bin/%s", out, name);
    snprintf(origin, sizeof origin, "br2-external/package/taq102-diag/%s", name);
    struct stat st;
    assert(stat(path, &st) == 0 && (st.st_mode & 0777) == 0755);
    FILE *installed = fopen(path, "rb");
    FILE *source = fopen(origin, "rb");
    assert(installed && source);
    int byte;
    do {
        byte = fgetc(source);
        assert(fgetc(installed) == byte);
    } while (byte != EOF);
    fclose(installed);
    fclose(source);
}

int main(void) {
    const char *names[] = { "panel-trap", "panel-trap-kmsg" };
    const char *out = getenv("TEST_OUT");
    assert(out);
    for (int i = 0; i < 2; i++) {
        char path[1024];
        snprintf(path, sizeof path, "%s/diag-target/usr/bin/%s", out, names[i]);
        // A previous passing run must not hide a missing install in this one.
        assert(unlink(path) == 0 || errno == ENOENT);
    }
    assert(system("make --no-print-directory -f tests/control-centre/fixtures/diag-install.mk install-test") == 0);
    for (int i = 0; i < 2; i++)
        check_installed(out, names[i]);
    puts("diag_install ok");
    return 0;
}
