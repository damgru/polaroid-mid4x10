// Decode the actual kernel datagram with the product library used by netd.
#include <string.h>
#include <sysutils/NetlinkEvent.h>

extern "C" int decode_alert(char *data, int length) {
    NetlinkEvent event;
    if (!event.decode(data, length, NetlinkListener::NETLINK_FORMAT_BINARY)
            || event.getAction() != NetlinkEvent::Action::kChange
            || !event.getSubsystem() || strcmp(event.getSubsystem(), "qlog")) return 0;
    const char *name = event.findParam("ALERT_NAME");
    const char *iface = event.findParam("INTERFACE");
    return name && !strcmp(name, "globalAlert") && iface && !strcmp(iface, "lo");
}
