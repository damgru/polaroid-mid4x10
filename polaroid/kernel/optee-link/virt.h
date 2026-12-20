#ifndef PLATFORM_CONFIG_H
#define PLATFORM_CONFIG_H
#include <mm/generic_ram_layout.h>
#define STACK_ALIGNMENT 64
/* QEMU virt only. Match the Linux banks in rockchip_monitor.py. */
#if CFG_TZDRAM_START == 0x68400000
#define CFG_DRAM_BASE 0x60000000
#else
#define CFG_DRAM_BASE 0x40000000
#endif
#if CFG_TZDRAM_START == 0x48400000 || CFG_TZDRAM_START == 0x68400000
#define CFG_DRAM_SIZE 0x08400000
#define CFG_NSEC_DDR_1_BASE (CFG_DRAM_BASE + 0x09400000)
#define CFG_NSEC_DDR_1_SIZE 0x36c00000
#else
#define CFG_DRAM_SIZE 0x40000000
#endif
#define GIC_BASE 0x08000000
#define GIC_SIZE 0x20000
#define GICD_BASE 0x08000000
#define GICC_BASE 0x08010000
#endif
