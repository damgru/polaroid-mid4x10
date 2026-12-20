/* QEMU virt secure RAM only. CPU1 waits here in monitor.S before OP-TEE. */
#include <arm.h>
#include <kernel/boot.h>
#include <mm/core_memprot.h>
#include <mm/core_mmu.h>
#include <sm/psci.h>

#define RELEASE_ADDR 0x0e000000
register_phys_mem_pgdir(MEM_AREA_IO_SEC, RELEASE_ADDR, 4096);

int psci_cpu_on(uint32_t cpu_id, uint32_t entry, uint32_t context_id)
{
    volatile uint32_t *release = phys_to_virt(RELEASE_ADDR, MEM_AREA_IO_SEC, 4);

    if (cpu_id != 1)
        return PSCI_RET_INVALID_PARAMETERS;
    if (!release || *release)
        return PSCI_RET_DENIED;

    boot_set_core_ns_entry(1, entry, context_id);
    *release = 1;
    dsb_ishst();
    sev();
    return PSCI_RET_SUCCESS;
}
