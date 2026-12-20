# Compile-only. Synthetic RAM is outside both Linux board address ranges.
ifneq ($(PLATFORM_FLAVOR),offline)
$(error Only the offline layout is supported)
endif
include ./core/arch/arm/cpu/cortex-a7.mk
$(call force,CFG_GIC,y)
$(call force,CFG_TEE_CORE_NB_CORE,1)
$(call force,CFG_SECURE_TIME_SOURCE_CNTPCT,y)
$(call force,CFG_EARLY_CONSOLE,n)
$(call force,CFG_8250_UART,n)
$(call force,CFG_DT,n)
$(call force,CFG_PSCI_ARM32,n)
$(call force,CFG_BOOT_SECONDARY_REQUEST,n)
$(call force,CFG_TZDRAM_START,0xb0000000)
$(call force,CFG_TZDRAM_SIZE,0x01000000)
$(call force,CFG_SHMEM_START,0xb1000000)
$(call force,CFG_SHMEM_SIZE,0x00200000)
