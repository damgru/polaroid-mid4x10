/* QEMU virt secure PL011 only. This is not a Rockchip UART address. */
#include <console.h>
#include <drivers/pl011.h>
#include <kernel/boot.h>
#include <mm/core_memprot.h>
#include <mm/core_mmu.h>

#define VIRT_SECURE_UART 0x09040000

static struct pl011_data uart __nex_bss;
register_phys_mem_pgdir(MEM_AREA_IO_SEC, VIRT_SECURE_UART, PL011_REG_SIZE);

void plat_console_init(void)
{
    pl011_init(&uart, VIRT_SECURE_UART, 24000000, 115200);
    register_serial_console(&uart.chip);
}
