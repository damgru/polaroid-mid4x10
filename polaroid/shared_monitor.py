"""Continue a virtual stock reset after replaying board setup in Unicorn."""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import socket
import struct
import subprocess
import tempfile

from check_sd_selector import BASE, load
from check_stock import require
from qemu_external import ENTRY, INITRD, STACK
from qemu_handoff import compare, connect_debugger, observe_linux, request
from qemu_stock_reset import reset_snapshot
from ram.rockchip_boot import command, monitor_env
from stock_clocks import replay
from stock_relocation import DEST, END, exercise

INPUTS = (0, 3066, 0x65600000, DEST + 0x5b34, ENTRY)


def transfer(sock, address, data):
    for offset in range(0, len(data), 1024):
        chunk = data[offset:offset + 1024]
        require(request(sock, f"M{address + offset:x},{len(chunk):x}:" + chunk.hex()) == b"OK",
                "QEMU rejected loader memory")
    compare(sock, address, data)


@dataclass
class Guest:
    vm: subprocess.Popen
    sock: socket.socket
    cpu: object
    secure: Path
    snapshot: tuple
    dual: bool = False
    quad: bool = False

    def verify(self):
        log = self.secure.read_bytes()
        require(log.count(b"Primary CPU switching to normal world boot") == 1 and b"Panic" not in log,
                "expected one clean OP-TEE startup")

    def resume(self, registers, tree, kernel, ram):
        require(registers == INPUTS, "unexpected relocated Linux inputs")
        regs = bytearray.fromhex(request(self.sock, "g").decode())
        require(struct.unpack("<17I", regs) == self.snapshot, "reset state changed during replay")
        code = bytes(self.cpu.mem_read(DEST, END))
        require(code[0x5b30:0x5b34] == struct.pack("<I", 0xe12fff36), "expected relocated BLX r6")
        from unicorn.arm_const import UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_SP
        # The tail leaves these registers intact through BLX. Only two
        # fields in the nonsecure stack frame are needed to repeat its loads.
        inputs = tuple(self.cpu.reg_read(reg) for reg in
                       (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_SP))
        mode, images, target, sp = inputs
        require((mode, images, target) == (0, STACK + 0x130, ENTRY) and
                STACK - 65536 + 16 <= sp <= STACK - 8 and sp % 4 == 0,
                f"unexpected bootrk frame {inputs}")
        descriptor = bytes(self.cpu.mem_read(images + 0x6c, 8))
        address, size = struct.unpack("<II", descriptor)
        require(address == INPUTS[2] and size, "missing bootrk FDT descriptor")
        for address, data, limit in ((ENTRY, kernel.read_bytes(), 0xc00000),
                                     (INITRD, ram.read_bytes(), 32 << 20),
                                     (sp + 4, struct.pack("<I", INPUTS[1]), 4),
                                     (images + 0x6c, descriptor, 8),
                                     (INPUTS[2], tree, 0x100000), (DEST, code, END)):
            require(0 < len(data) <= limit and self.cpu.mem_read(address, len(data)) == data,
                    f"unexpected loader bytes at {address:#x}")
            transfer(self.sock, address, data)
        # Leave r0-r2 and LR to the loader. Verify them at BLX and zImage.
        struct.pack_into("<3I", regs, 16, mode, images, target)
        struct.pack_into("<I", regs, 52, sp)
        struct.pack_into("<I", regs, 60, 0x63000000)
        require(request(self.sock, "G" + regs.hex()) == b"OK" and
                request(self.sock, "g") == regs.hex().encode(), "cannot enter SMC checks")
        observe_linux(self.sock, registers, blx=True)


@contextmanager
def start(tmp, work, selector, build, card, *, trace_rng, sd_payload=None, single_bank=False,
          dw_qemu=None, withhold_rng=False, crypto=False, lvds=False, brightness=False, dual=False, quad=False):
    require(not (dual and quad), "choose a single CPU profile")
    require(not (dual or quad) or (dw_qemu and lvds and single_bank and sd_payload is not None),
            "shared dual or quad requires DW LVDS with stored U-Boot")
    require(not crypto or (dw_qemu and withhold_rng and not trace_rng),
            "virtual Crypto v1 requires exclusive use of the DW guest")
    expected = load(selector)
    payload = expected if sd_payload is None else sd_payload
    require(payload == expected, "MiniLoader payload differs from verified U-Boot")
    stock = tmp / "stock"
    stock.write_bytes(payload)
    cmd, _ = command(work, tmp, build / "arch/arm/boot/zImage", None, "", card,
                     product_boot=True, relocated_tree=b"", trace_rng=trace_rng,
                     loader_regs=INPUTS, stock_reset=stock, dual=dual, quad=quad, dw_qemu=dw_qemu, withhold_rng=withhold_rng)
    if withhold_rng:
        require(not any("virtio-rng-device" in str(item) for item in cmd), "unexpected RNG in control guest")
    with tempfile.TemporaryDirectory(dir="/tmp") as directory, socket.socket(socket.AF_UNIX) as sock:
        address = directory + "/entry"
        cmd.extend(["-S", "-gdb", f"unix:{address},server=on,wait=off"])
        with (tmp / "normal.log").open("wb") as stream, subprocess.Popen(
                cmd, env=monitor_env(dw_qemu, crypto=crypto, lvds=lvds), stdin=subprocess.PIPE,
                stderr=subprocess.STDOUT if brightness else None, stdout=stream) as vm:
            try:
                connect_debugger(sock, vm, address)
                snapshot, stack = reset_snapshot(sock)
                require(snapshot[15] == BASE + 0xf08 and snapshot[16] & 255 == 0x93,
                        "unexpected reset PC or CPSR")
                cpu = replay(payload, snapshot, stack)
                exercise(cpu, payload, 0x33313043, single_bank=single_bank)
                guest = Guest(vm, sock, cpu, tmp / "secure.log", snapshot, dual, quad)
                guest.verify()
                require(b"Secondary CPU" not in guest.secure.read_bytes(), "secondary ran before Linux")
                print("PASS stock reset breakpoints and Unicorn relocation with reset VM paused")
                yield guest
            finally:
                if vm.poll() is None:
                    vm.kill()
