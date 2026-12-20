/* QEMU virt only. ARM32 OP-TEE uses LR for the nonsecure entry. */
.syntax unified
.cpu cortex-a7
.arm
.global _start
_start:
    mov r0, #0
    mov r1, #0
    mov r2, #0
    mov r3, #0
    mov lr, #0x41000000
    mov pc, #0xb0000000

.section .nonsecure, "ax"
.macro expect reg, value
    ldr r4, =\value
    cmp \reg, r4
    bne fail
.endm
    mov r7, #0
    ldr r0, =0xbf00ff01  /* CALLS_UID */
    smc #0
    expect r0, 0x384fb3e0
    expect r1, 0xe7f811e3
    expect r2, 0xaf630002
    expect r3, 0xa5d5c51b
    ldr r0, =0xb2000009  /* EXCHANGE_CAPABILITIES */
    mov r1, #1          /* uniprocessor */
    smc #0
    expect r0, 0
    tst r1, #1          /* reserved SHM */
    beq fail
    ldr r0, =0xb2000007  /* GET_SHM_CONFIG */
    smc #0
    expect r0, 0
    expect r1, 0xb1000000
    expect r2, 0x200000
    expect r3, 1
    adr r1, ok
    bl print
    mov r0, #0
    mvn r1, #0
    mov r2, #0x46000000
    mov pc, #0x44000000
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
