// Verify the compiled Android policy with the matching AOSP host libsepol.
#include <sepol/policydb/services.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "Failed at %d: %s\n", __LINE__, #x); exit(1); } } while (0)
#define PANEL "/devices/platform/backlight/backlight/backlight/"

static void check_access(const char *domain, const char *path, int read, int write)
{
    sepol_security_id_t source, target;
    sepol_security_class_t file;
    sepol_access_vector_t read_bit, write_bit, open_bit;
    struct sepol_av_decision decision;

    CHECK(!sepol_string_to_security_class("file", &file));
    CHECK(!sepol_string_to_av_perm(file, "read", &read_bit));
    CHECK(!sepol_string_to_av_perm(file, "write", &write_bit));
    CHECK(!sepol_string_to_av_perm(file, "open", &open_bit));
    CHECK(!sepol_context_to_sid(domain, strlen(domain) + 1, &source));
    CHECK(!sepol_genfs_sid("sysfs", path, file, &target));
    CHECK(!sepol_compute_av(source, target, file, read_bit | write_bit | open_bit, &decision));
    if (!!(decision.allowed & read_bit) != read || !!(decision.allowed & write_bit) != write ||
        ((read || write) && !(decision.allowed & open_bit))) {
        fprintf(stderr, "%s unexpected permissions on %s\n", domain, path);
        exit(1);
    }
}

int main(int argc, char **argv)
{
    CHECK(argc == 2);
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

    const char *composer = "u:r:hal_graphics_composer_default:s0";
    const char *allocator = "u:r:hal_graphics_allocator_default:s0";
    check_access(composer, PANEL "bl_power", 1, 1);
    check_access(composer, PANEL "brightness", 0, 1);
    check_access(composer, PANEL "max_brightness", 1, 0);
    check_access(composer, PANEL "scale", 1, 0);
    check_access(composer, PANEL "actual_brightness", 0, 0);
    check_access(composer, PANEL "uevent", 0, 0);
    check_access(composer, "/devices/platform/backlight/backlight/other/brightness", 0, 0);
    check_access(allocator, PANEL "bl_power", 0, 0);
    check_access(allocator, PANEL "brightness", 0, 0);
    puts("PASS PWM backlight policy for the Rockchip composer");
    return 0;
}
