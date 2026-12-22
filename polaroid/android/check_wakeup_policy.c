// Host-only libsepol check of an already compiled Android binary policy.
#include <sepol/policydb/services.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "Failed at %d: %s\n", __LINE__, #x); exit(1); } } while (0)

static void check_file(const char *source_path, const char *suffix, int wakeup)
{
    char path[256];
    const char domain[] = "u:r:system_suspend:s0";
    sepol_security_id_t source, target;
    sepol_security_class_t file;
    sepol_access_vector_t read_bit, write_bit;
    struct sepol_av_decision decision;
    sepol_security_context_t label;
    size_t len;

    snprintf(path, sizeof(path), "/devices/platform/%s/%s", source_path, suffix);
    CHECK(!sepol_string_to_security_class("file", &file));
    CHECK(!sepol_string_to_av_perm(file, "read", &read_bit));
    CHECK(!sepol_string_to_av_perm(file, "write", &write_bit));
    CHECK(!sepol_context_to_sid(domain, sizeof(domain), &source));
    CHECK(!sepol_genfs_sid("sysfs", path, file, &target));
    CHECK(!sepol_sid_to_context(target, &label, &len));
    const char *expected = wakeup ? "u:object_r:sysfs_wakeup:s0" : "u:object_r:sysfs_batteryinfo:s0";
    if (strcmp(label, expected)) {
        fprintf(stderr, "%s has %s, expected %s\n", path, label, expected);
        exit(1);
    }
    free(label);
    CHECK(!sepol_compute_av(source, target, file, read_bit | write_bit, &decision));
    CHECK(!!(decision.allowed & read_bit) == wakeup);
    CHECK(!(decision.allowed & write_bit));
}

int main(int argc, char **argv)
{
    CHECK(argc == 2 || (argc == 3 && !strcmp(argv[2], "--power-key")));
    FILE *f = fopen(argv[1], "rb");
    CHECK(f && !fseek(f, 0, SEEK_END));
    long length = ftell(f);
    CHECK(length > 0 && length <= 64 * 1024 * 1024);
    rewind(f);
    void *data = malloc(length);
    CHECK(data && fread(data, length, 1, f) == 1);
    fclose(f);
    CHECK(!sepol_load_policy(data, length));
    free(data);
    const char *sources[] = {
        "power-monitor/power_supply/battery", "power-monitor/power_supply/ac",
        "power-monitor/power_supply/usb", "gpio-keys",
    };
    // WakeLockEntryList.cpp FIELDS in Android 17, including the source name.
    const char *fields[] = {
        "name", "active_count", "last_change_ms", "max_time_ms", "total_time_ms",
        "active_time_ms", "event_count", "expire_count", "prevent_suspend_time_ms", "wakeup_count",
    };
    for (size_t i = 0; i < (argc == 3 ? 4u : 3u); i++) {
        char suffix[96];
        for (size_t j = 0; j < sizeof(fields) / sizeof(fields[0]); j++) {
            snprintf(suffix, sizeof(suffix), "wakeup%zu/%s", i, fields[j]);
            check_file(sources[i], suffix, 1);
        }
        check_file(sources[i], "wakeup123/expire_count", 1);
        if (i < 3)
            check_file(sources[i], i ? "online" : "capacity", 0);
    }
    check_file("power-monitor/power_supply/other", "wakeup0/wakeup_count", 0);
    puts("PASS system_suspend read-only access to the three supply wakeup sources");
    if (argc == 3)
        puts("PASS system_suspend read-only access to the power key wakeup source");
    return 0;
}
