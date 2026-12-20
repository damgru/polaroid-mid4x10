#ifndef PLATFORM_CONFIG_H
#define PLATFORM_CONFIG_H
#include <mm/generic_ram_layout.h>
#define STACK_ALIGNMENT 64
/* QEMU virt only. Linux sees the first GiB via mem=1024M. */
#define CFG_DRAM_BASE 0x40000000
#define CFG_DRAM_SIZE 0x40000000
#define GIC_BASE 0x08000000
#define GIC_SIZE 0x20000
#define GICD_BASE 0x08000000
#define GICC_BASE 0x08010000
#endif
