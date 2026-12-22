// QEMU-only test linked against the product's Bionic libraries.
#include <fcntl.h>
#include <linux/genetlink.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

static int load_modules(void)
{
    static const char *const paths[] = {
#ifdef TOUCH_TEST
        "/silead.ko", "/mid4x10_touch_test.ko",
#endif
#ifdef RADIO_GPIO_TEST
        "/mid4x10_gpio.ko", "/mid4x10_gpio_test.ko",
#endif
        "/libarc4.ko", "/crc-ccitt.ko", "/btrtl.ko", "/hci_uart.ko", "/r8723bs.ko"
    };
    for (unsigned i = 0; i < sizeof(paths) / sizeof(paths[0]); ++i) {
        int fd = open(paths[i], O_RDONLY);
        const char *args = "";
#ifdef TOUCH_RAW
        if (!__builtin_strcmp(paths[i], "/mid4x10_touch_test.ko"))
            args = "raw_axes=1";
#endif
        if (fd < 0 || syscall(__NR_finit_module, fd, args, 0) != 0) {
            write(1, paths[i], __builtin_strlen(paths[i]));
            return 0;
        }
        close(fd);
    }
    return 1;
}

// Resolve the nl80211 family without scanning or configuring an interface.
static int wireless_family(void)
{
    struct {
        struct nlmsghdr header;
        struct genlmsghdr command;
        struct nlattr attribute;
        char name[8];
    } request = {
        .header = {.nlmsg_len = sizeof(request), .nlmsg_type = GENL_ID_CTRL,
                   .nlmsg_flags = NLM_F_REQUEST, .nlmsg_seq = 1},
        .command = {.cmd = CTRL_CMD_GETFAMILY, .version = 1},
        .attribute = {.nla_type = CTRL_ATTR_FAMILY_NAME,
                      .nla_len = NLA_HDRLEN + sizeof("nl80211")},
        .name = "nl80211"
    };
    struct sockaddr_nl kernel = {.nl_family = AF_NETLINK};
    struct {
        struct nlmsghdr header;
        struct genlmsghdr command;
        char data[4096];
    } response;
    int fd = socket(AF_NETLINK, SOCK_RAW, NETLINK_GENERIC);
    if (fd < 0 || sendto(fd, &request, sizeof(request), 0,
                         (struct sockaddr *)&kernel, sizeof(kernel)) != sizeof(request))
        return 0;
    int n = recv(fd, &response, sizeof(response), 0);
    close(fd);
    return n >= NLMSG_HDRLEN + GENL_HDRLEN && response.header.nlmsg_type == GENL_ID_CTRL &&
           response.header.nlmsg_seq == 1 && response.command.cmd == CTRL_CMD_NEWFAMILY;
}

int radio_ready(void)
{
    if (!load_modules() || !wireless_family())
        return 0;
    int hci = socket(AF_BLUETOOTH, SOCK_RAW, 1); // BTPROTO_HCI
    if (hci < 0)
        return 0;
    close(hci);
#ifdef TOUCH_TEST
    extern int touch_ready(void);
    return touch_ready();
#else
    return 1;
#endif
}
