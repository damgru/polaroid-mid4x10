/* Test-only substitute for libusb. No passthrough to USB devices. */
#include <libusb-1.0/libusb.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int token;
static libusb_device *devices[] = { (libusb_device *)&token, NULL };
static const struct libusb_endpoint_descriptor endpoints[] = {
    { .bEndpointAddress = 1, .bmAttributes = LIBUSB_TRANSFER_TYPE_BULK },
    { .bEndpointAddress = 0x81, .bmAttributes = LIBUSB_TRANSFER_TYPE_BULK },
};
static const struct libusb_interface_descriptor alt = {
    .bInterfaceClass = 255, .bInterfaceSubClass = 6, .bInterfaceProtocol = 5,
    .bNumEndpoints = 2, .endpoint = endpoints,
};
static const struct libusb_interface interface = { .altsetting = &alt, .num_altsetting = 1 };
static struct libusb_config_descriptor config = { .bNumInterfaces = 1, .interface = &interface };

static void record(unsigned index, unsigned char *data, size_t size)
{
    FILE *f = fopen("/trace", "ab");
    if (!f || fprintf(f, "%u %zu\n", index, size) < 0 ||
        fwrite(data, 1, size, f) != size || fclose(f))
        _Exit(90);
}

int libusb_init(libusb_context **ctx)
{
    if (ctx)
        *ctx = (libusb_context *)&token;
    return 0;
}
void libusb_exit(libusb_context *ctx) {}
ssize_t libusb_get_device_list(libusb_context *ctx, libusb_device ***out)
{
    *out = devices;
    return 1;
}
void libusb_free_device_list(libusb_device **list, int unref) {}
libusb_device *libusb_ref_device(libusb_device *dev) { return dev; }
void libusb_unref_device(libusb_device *dev) {}
uint8_t libusb_get_bus_number(libusb_device *dev) { return 1; }
uint8_t libusb_get_port_number(libusb_device *dev) { return 2; }
int libusb_get_device_descriptor(libusb_device *dev, struct libusb_device_descriptor *desc)
{
    *desc = (struct libusb_device_descriptor){
        .idVendor = 0x2207, .idProduct = 0x310d, .bcdDevice = 0x0100,
        .bcdUSB = getenv("LOADER") ? 0x0201 : 0x0200, .bNumConfigurations = 1,
    };
    return 0;
}
int libusb_get_active_config_descriptor(libusb_device *dev, struct libusb_config_descriptor **out)
{
    *out = &config;
    return 0;
}
void libusb_free_config_descriptor(struct libusb_config_descriptor *desc) {}
int libusb_open(libusb_device *dev, libusb_device_handle **out)
{
    *out = (libusb_device_handle *)&token;
    return 0;
}
void libusb_close(libusb_device_handle *handle) {}
int libusb_claim_interface(libusb_device_handle *handle, int number) { return number ? -1 : 0; }
int libusb_reset_device(libusb_device_handle *handle) { _Exit(91); }

int libusb_bulk_transfer(libusb_device_handle *handle, unsigned char ep,
                         unsigned char *data, int size, int *done, unsigned timeout)
{
    static unsigned char status[13] = "USBS";
    if (ep == 1 && size == 31) {
        memcpy(status + 4, data + 4, 4);
    } else if (ep == 0x81 && size == 13) {
        status[12] = getenv("FAULT") != NULL;
        memcpy(data, status, size);
    } else {
        _Exit(92);
    }
    record(ep, data, size);
    *done = size;
    return 0;
}

int libusb_control_transfer(libusb_device_handle *handle, uint8_t type, uint8_t request,
                            uint16_t value, uint16_t index, unsigned char *data,
                            uint16_t size, unsigned timeout)
{
    if (type != 0x40 || request != 0x0c || value)
        _Exit(93);
    record(index, data, size);
    const char *fault = getenv("FAULT");
    if (fault && !strcmp(fault, "short"))
        return index == 0x472 ? size - 1 : size;
    return fault ? LIBUSB_ERROR_IO : size;
}
