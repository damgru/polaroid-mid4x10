// Exercise the generated LVDS EGL device selection with a fake DRM primary.
#include <assert.h>
#include <stdbool.h>
#include <string.h>

static struct { struct { bool ForceSoftware; } Options; } display;
static struct { int fd_render_gpu; } dri;
static struct version { const char *name; } driver = { "rockchip" };
typedef struct version *drmVersionPtr;
static bool compositor, master, deny_drop, available;
static int opened, dropped, closed, probed, enumerated;

static int loader_open_device(const char *path)
{
    assert(!strcmp(path, "/dev/dri/card0"));
    opened++;
    return available ? 7 : -1;
}

static int drmDropMaster(int fd)
{
    assert(fd == 7 && master);
    dropped++;
    if (deny_drop)
        return -1;
    master = false;
    return 0;
}

#define vm_display_process() compositor
#define droid_open_device(d, sw) (++enumerated, true)
#define drmGetVersion(fd) (&driver)
#define drmFreeVersion(v) ((void)(v))
#define drmIsMaster(fd) master
#define droid_probe_device(d, sw) (assert(!master && dri.fd_render_gpu == 7 && (sw)), ++probed, true)
#define close(fd) (assert((fd) == 7), ++closed)

static bool select_device(bool software)
{
    bool device_opened = false, force_pure_swrast = false;
    display.Options.ForceSoftware = software;
    dri.fd_render_gpu = -1;
    opened = dropped = closed = probed = enumerated = 0;
#define disp (&display)
#define dri2_dpy (&dri)
#include "selection.inc"
    return device_opened;
}

int main(void)
{
    compositor = available = master = true;
    assert(select_device(true));
    assert(!enumerated && dropped == 1 && probed == 1 && !closed);
    assert(select_device(true));
    assert(!enumerated && !dropped && probed == 1 && !closed);

    master = deny_drop = true;
    assert(!select_device(true));
    assert(dropped == 1 && !probed && closed == 1 && dri.fd_render_gpu == -1);
    driver.name = "other";
    assert(!select_device(true));
    assert(!dropped && !probed && closed == 1);
    available = false;
    assert(!select_device(true));
    assert(opened == 1 && !closed && !probed);
    compositor = false;
    assert(!select_device(true));
    assert(!enumerated && !opened);
    assert(select_device(false));
    assert(enumerated == 1 && !opened);
}
