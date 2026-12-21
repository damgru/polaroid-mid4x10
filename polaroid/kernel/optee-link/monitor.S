/* QEMU virt only. ARM32 OP-TEE uses LR for the nonsecure entry. */
.syntax unified
.cpu cortex-a7
.arm
.global _start
_start:
.ifdef DUAL
    mrc p15, 0, r0, c0, c0, 5
    ands r0, r0, #0xff
    beq 2f
    /* Keep CPU1 at offset zero for older dual monitors. */
    sub r0, r0, #1
    ldr r1, =0x0e000000
    add r1, r1, r0, lsl #2
1:
    ldr r0, [r1]
    cmp r0, #1
    wfene
    bne 1b
    dmb ish
2:
.endif
    mov r0, #0
    mov r1, #0
    mov r2, #0
    mov r3, #0
    ldr lr, =NS_ENTRY
    ldr pc, =TEE_BASE

.section .nonsecure, "ax"
.macro expect reg, value
    ldr r4, =\value
    cmp \reg, r4
    bne fail
.endm
.ifdef SHARED_BOOT
    push {r4-r7}
.endif
    mov r7, #0
    ldr r0, =0xbf00ff01  /* CALLS_UID */
    smc #0
    expect r0, 0x384fb3e0
    expect r1, 0xe7f811e3
    expect r2, 0xaf630002
    expect r3, 0xa5d5c51b
    ldr r0, =0xb2000009  /* EXCHANGE_CAPABILITIES */
.ifdef DUAL
    mov r1, #0
.else
    mov r1, #1          /* uniprocessor */
.endif
    smc #0
    expect r0, 0
    tst r1, #1          /* reserved SHM */
    beq fail
    ldr r0, =0xb2000007  /* GET_SHM_CONFIG */
    smc #0
    expect r0, 0
    expect r1, SHM_BASE
    expect r2, 0x200000
    expect r3, 1
    adr r1, ok
    bl print
.ifdef SHARED_BOOT
    /* Resume after the cache callback. The relocated bootrk tail reads
     * r2 from the image descriptor and r1 from the loader stack. */
    pop {r4-r7}
    ldr pc, =(BOOTRK_LR - 0x2c)
.else
    mov r0, #0
.ifdef BOOTRK_LR
    /* Only restore Linux inputs after the last SMC and console call. */
    ldr r1, =MACHINE_ID
    ldr lr, =BOOTRK_LR
.else
    mvn r1, #0
.endif
    ldr r2, =DTB_ADDR
    ldr pc, =KERNEL_ADDR
.endif
fail:
    adr r1, error
    bl print
2:
    wfi
    b 2b
print:
    mov r2, #0x09000000
1:
    ldrb r0, [r1], #1
    cmp r0, #0
    strne r0, [r2]
    bne 1b
    bx lr
ok: .asciz "OPTEE UID CAPS SHM PASS\n"
error: .asciz "OPTEE FAIL\n"
