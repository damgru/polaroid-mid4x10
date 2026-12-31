"""Install the pinned Android quota2 match in a private Linux 7.3.9 export."""
import argparse
from hashlib import sha256
from pathlib import Path


def checked(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"unexpected input: {path.name}")
    return data


def prepare(linux, ack):
    makefile = linux / "net/netfilter/Makefile"
    original = checked(makefile, "8a087a13ad0e332a97bd78a315b3df513a3c06564608ad2b41ec47ca43e69713")
    src = checked(ack / "xt_quota2.c", "f3875f26c6200c7fc6a8e0551cd12808dff901adce999c215634192b88a6a94d")
    header = checked(ack / "xt_quota2.h", "b61e0c65914a21a1d31b4df339c949439885fc609bdd5625aa573b1d509298cc")
    # Android 17 libsysutils expects a 64-bit kernel QLOG layout even on ARM.
    # Leave the xtables revision 3 control structure and quota arithmetic alone.
    start = src.index(b"typedef struct ulog_packet_msg {")
    end = src.index(b"} ulog_packet_msg_t;") + len(b"} ulog_packet_msg_t;")
    msg = src[start:end].replace(b"unsigned long mark", b"__u64 mark")
    msg = msg.replace(b"long timestamp_", b"__s64 timestamp_")
    msg = msg.replace(b"size_t data_len", b"__u64 data_len")
    msg += b"""
/* MID4X10: match Android 17 NetlinkEvent::parseUlogPacketMessage. */
static_assert(sizeof(ulog_packet_msg_t) == 192);
static_assert(offsetof(ulog_packet_msg_t, indev_name) == 28);
static_assert(offsetof(ulog_packet_msg_t, outdev_name) == 44);
static_assert(offsetof(ulog_packet_msg_t, prefix) == 72);"""
    source_out = linux / "net/netfilter/xt_quota2.c"
    header_out = linux / "include/linux/netfilter/xt_quota2.h"
    if any(p.exists() or p.is_symlink() for p in (source_out, header_out)) or makefile.is_symlink():
        raise ValueError("use a fresh private kernel export")
    with source_out.open("xb") as out:
        out.write(src[:start] + msg + src[end:])
    with header_out.open("xb") as out:
        out.write(header)
    makefile.write_bytes(original + b"""
ifeq ($(CONFIG_NETFILTER_XT_MATCH_QUOTA),y)
obj-y += xt_quota2.o
CFLAGS_xt_quota2.o += -DCONFIG_NETFILTER_XT_MATCH_QUOTA2_LOG
endif
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("linux", type=Path)
    parser.add_argument("ack", type=Path)
    args = parser.parse_args()
    prepare(args.linux, args.ack)
