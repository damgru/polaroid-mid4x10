// QEMU-only /system/bin/init stand-in. Check the ARM EABI entry stack
// and report the transition via stdout (AOSP redirects it to /dev/kmsg).
.syntax unified
.arm
.global _start
_start:
    mov r7, #20                 // getpid
    svc #0
    cmp r0, #1
    bne exit
    ldr r0, [sp]
    cmp r0, #2
    bne restart
    ldr r0, [sp, #8]
    adr r1, expected
compare:
    ldrb r2, [r0], #1
    ldrb r3, [r1], #1
    cmp r2, r3
    bne restart
    cmp r2, #0
    bne compare
    mov r0, #1
    adr r1, message
    ldr r2, =length
    mov r7, #4                  // write
    svc #0
restart:
    ldr r0, =0xfee1dead
    ldr r1, =672274793
    ldr r2, =0x01234567
    mov r3, #0
    mov r7, #88                 // reboot
    svc #0
exit:
    mov r0, #1
    mov r7, #1
    svc #0
expected:
    .asciz "selinux_setup"
message:
    .ascii "<5>MIDB147PCE51: PID1 received selinux_setup\n"
.equ length, . - message
