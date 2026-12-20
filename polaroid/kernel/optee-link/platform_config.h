#ifndef PLATFORM_CONFIG_H
#define PLATFORM_CONFIG_H
#include <mm/generic_ram_layout.h>
#define STACK_ALIGNMENT 64
#define GIC_BASE 0x10139000
#define GIC_SIZE 0x2000
#define GICD_BASE 0x10139000
#define GICC_BASE 0x1013a000
/* Reference constants only. Neither block is programmed by this build. */
#define GRF_BASE 0x20008000
#define CRU_BASE 0x20000000
#endif
