# All layouts are synthetic. The split variant requires the virtual GIC.
ifeq ($(filter offline virtsplit virtrkram virtrkgic virtrkdual virtrkquad,$(PLATFORM_FLAVOR)),)
$(error Unsupported test layout)
endif
include ./core/arch/arm/cpu/cortex-a7.mk
$(call force,CFG_GIC,y)
$(call force,CFG_SECURE_TIME_SOURCE_CNTPCT,y)
$(call force,CFG_EARLY_CONSOLE,n)
$(call force,CFG_8250_UART,n)
$(call force,CFG_DT,n)
ifneq ($(filter virtrkdual virtrkquad,$(PLATFORM_FLAVOR)),)
$(call force,CFG_TEE_CORE_NB_CORE,$(if $(filter virtrkquad,$(PLATFORM_FLAVOR)),4,2))
$(call force,CFG_PSCI_ARM32,y)
$(call force,CFG_BOOT_SECONDARY_REQUEST,y)
else
$(call force,CFG_TEE_CORE_NB_CORE,1)
$(call force,CFG_PSCI_ARM32,n)
$(call force,CFG_BOOT_SECONDARY_REQUEST,n)
endif
ifneq ($(filter virtsplit virtrkram virtrkgic virtrkdual virtrkquad,$(PLATFORM_FLAVOR)),)
$(call force,CFG_PL011,y)
$(call force,CFG_TZDRAM_SIZE,0x00e00000)
ifneq ($(filter virtrkram virtrkgic virtrkdual virtrkquad,$(PLATFORM_FLAVOR)),)
$(call force,CFG_TZDRAM_START,0x68400000)
$(call force,CFG_SHMEM_START,0x69200000)
else
$(call force,CFG_TZDRAM_START,0x48400000)
$(call force,CFG_SHMEM_START,0x49200000)
endif
else
$(call force,CFG_TZDRAM_START,0xb0000000)
$(call force,CFG_TZDRAM_SIZE,0x01000000)
$(call force,CFG_SHMEM_START,0xb1000000)
endif
$(call force,CFG_SHMEM_SIZE,0x00200000)
