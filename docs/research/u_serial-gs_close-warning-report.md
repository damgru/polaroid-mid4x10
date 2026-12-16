# Draft report: `u_serial` WARNING in `gs_close()` (not sent)

Draft for linux-usb (gadget maintainers). Sending it is an external write and needs the owner.
Research only: it is not ready to send. First reproduce it on a clean (non-tainted) boot and read `u_serial.c:703` in the exact tree that was running.

Subject: usb: gadget: u_serial: WARNING in gs_close() when the shell on ttyGS0 is killed at shutdown

```
On kernel 7.3.0-rc2-g28924df2a08f-dirty #8 (ARM32, Rockchip RK3126C, dwc2 in device mode, g_serial/ACM), a shell is attached to ttyGS0. When the shell exits, tty_release() calls gs_close() and this warning fires at drivers/usb/gadget/function/u_serial.c:703 (line numbers refer to the exact, dirty tree, not to a clean 7.3.0-rc2). The system kept running afterwards in the captured trace; I have not checked for other effects.

History: the warning was first noticed earlier when the host Mac rebooted with the ACM console open. The trace below was not captured then. It was captured when the tablet itself was rebooted from the shell (sync; reboot). Whether host disappearance triggers the same warning is unconfirmed.

WARNING: drivers/usb/gadget/function/u_serial.c:703 at gs_close+0x158/0x1e8, CPU#0: sh/100
Tainted: [D]=DIE
Call trace:
 warn_slowpath_fmt from gs_close+0x158/0x1e8
 gs_close from tty_release+0xe0/0x460
 tty_release from __fput+0xd0/0x2dc
 __fput from task_work_run+0x8c/0xbc
 task_work_run from do_exit+0x2d8/0xa18
 do_exit from do_group_exit+0x34/0x84
 get_signal from do_work_pending+0x204/0x4bc

Caveat: the kernel was already tainted D (DIE) by an earlier oops whose relation to this warning is unknown, and the trace above was captured during a tablet-initiated userspace shutdown (SIGKILL to all processes), not a host unplug or host reboot. I have not yet reproduced it on a clean boot.
```

Evidence: `docs/evidence/2026-09-10-wifi/v59-clock-cut-and-bcb-inspection.log` lines 116-136.
