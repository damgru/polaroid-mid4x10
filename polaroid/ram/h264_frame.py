"""Generate Baseline IDR and P slices for the RK3126 request probe."""
WIDTH, HEIGHT = 640, 480


def ue(value):
    bits = f"{value + 1:b}"
    return "0" * (len(bits) - 1) + bits


def packed(bits):
    return int(bits.ljust((len(bits) + 7) // 8 * 8, "0"), 2).to_bytes((len(bits) + 7) // 8, "big")


def nal(header, data):
    # This fixture has no emulation-prevention sequences in its RBSP.
    if any(bytes([0, 0, x]) in data for x in range(4)):
        raise ValueError("unescaped RBSP")
    return bytes([0, 0, 0, 1, header]) + data


def headers():
    # Baseline level 3, frame_num uses four bits, POC type 2, one reference.
    sps = ue(0) + ue(0) + ue(2) + ue(1) + "0"
    sps += ue(WIDTH // 16 - 1) + ue(HEIGHT // 16 - 1) + "11001"
    # PPS 0, CAVLC, default QP, explicit deblocking control.
    pps = ue(0) * 2 + "00" + ue(0) * 3 + "000" + ue(0) * 3 + "1001"
    return nal(0x67, bytes([66, 0, 30]) + packed(sps)) + nal(0x68, packed(pps))


def idr(index=0):
    # Alternate idr_pic_id and change every sample to expose stale DMA-BUF data.
    if index not in (0, 1):
        raise ValueError("expected IDR index 0 or 1")
    chroma = bytes([80 + index * 32]) * 64 + bytes([160 + index * 32]) * 64
    # Keep each NAL smaller than one raw frame. Each row group is a
    # separate slice of the same IDR with no filtering across tile edges.
    slices = []
    for first in range(0, HEIGHT // 16, 10):
        bits = ue(first * (WIDTH // 16)) + ue(2) + ue(0) + "0000" + ue(index) + "00" + ue(0) + ue(1)
        body = bytearray()
        for row in range(first, first + 10):
            for col in range(WIDTH // 16):
                body.extend(packed(bits + ue(25)))
                bits = ""
                body.extend(bytes([16 + (row * 7 + col * 3 + index * 100) % 200]) * 256)
                body.extend(chroma)
        body.append(128)
        slices.append(nal(0x65, body))
    return b"".join(slices)


def predicted(index=1):
    if not 1 <= index <= 31:
        raise ValueError("expected P picture index 1..31")
    # The four-bit frame_num wraps at 16. POC type 2 retains the full
    # order via FrameNumOffset. Use one sliding reference, no deblocking.
    bits = ue(0) * 3 + f"{index % 16:04b}" + "000" + ue(0) + ue(1)
    # Walk left along the last row. P_Skip after I_PCM inherits every
    # previously changed tile. No trailing skip run in the first P slice.
    blocks = (WIDTH // 16) * (HEIGHT // 16)
    header = packed(bits + ue(blocks - index) + ue(30))
    pcm = bytes([222]) * 256 + bytes([44]) * 64 + bytes([208]) * 64
    trailing = ue(index - 1) if index > 1 else ""
    return nal(0x41, header + pcm + packed(trailing + "1"))
