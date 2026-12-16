// SOURCES: status.c
// The rows below are what /proc/net/wireless printed on the tablet, in the
// kernel's column format: wlan0 associated at -37 dBm on 2026-09-07, and the
// same interface UP with NO-CARRIER, which reads -256 dBm in both level and
// noise. status_wifi_read_from must keep the first and drop the second.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "status.h"

static const char *header =
    "Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE\n"
    " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n";

static void write_table(const char *path, const char *rows) {
    FILE *file = fopen(path, "w");
    assert(file != NULL);
    assert(fputs(header, file) >= 0 && fputs(rows, file) >= 0);
    assert(fclose(file) == 0);
}

int main(void) {
    struct status status;
    char path[] = "/tmp/taq102-audit/wireless-XXXXXX";
    int fd = mkstemp(path);
    assert(fd >= 0 && close(fd) == 0);

    // Associated: the link the panel showed on glass, three bars.
    write_table(path, " wlan0: 0000  100.  -37.  -256.        0      0      0      0      0        0\n");
    memset(&status, 0x55, sizeof status);
    status_wifi_read_from(&status, path);
    assert(status.have_wifi && status.quality == 100 && status.level == -37);
    assert(status_wifi_bars(&status) == 3);

    // UP with NO-CARRIER: listed, but no radio measured -256 dBm.
    write_table(path, " wlan0: 0000    0.  -256.  -256.        0      0      0      0      0        0\n");
    status_wifi_read_from(&status, path);
    assert(!status.have_wifi && status_wifi_bars(&status) == 0);

    // The same row as the journal transcribed it, without the column padding.
    write_table(path, "wlan0: 0 0. -256. -256.\n");
    status_wifi_read_from(&status, path);
    assert(!status.have_wifi);

    // The gate's edge: -99 dBm is a weak link, -100 dBm is not a link.
    write_table(path, " wlan0: 0000    5.  -99.  -256.        0      0      0      0      0        0\n");
    status_wifi_read_from(&status, path);
    assert(status.have_wifi && status.level == -99 && status_wifi_bars(&status) == 1);
    write_table(path, " wlan0: 0000    5.  -100.  -256.        0      0      0      0      0        0\n");
    status_wifi_read_from(&status, path);
    assert(!status.have_wifi);

    // Another interface's row is not wlan0's, and no table at all is no link.
    write_table(path, "  p2p0: 0000   70.  -40.  -256.        0      0      0      0      0        0\n");
    status_wifi_read_from(&status, path);
    assert(!status.have_wifi);
    assert(remove(path) == 0);
    status_wifi_read_from(&status, path);
    assert(!status.have_wifi);
    puts("status_wifi ok");
    return 0;
}
