/* QEMU virt only, no physical board addresses. Preserve the firmware DT
 * away from the Linux decompression area, then enter the ARM zImage. */
.syntax unified
.arm
.global _start
_start:
 mov r0, #0x40000000
 mov r2, #0x46000000
 mov r1, r2
 mov r3, #0x100000
1:
 ldr r4, [r0], #4
 str r4, [r1], #4
 subs r3, r3, #4
 bne 1b
 dsb sy
 mov r0, #0
 mvn r1, #0
 mov pc, #0x44000000
