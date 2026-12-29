// SPDX-License-Identifier: GPL-2.0-only
/* Diskless QEMU only. Exercise the normal VMAP lazy purge path. */
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/smp.h>
#include <linux/vmalloc.h>

struct mapping {
	u32 *data;
	unsigned int pages;
	u32 seed;
	atomic_t checked;
};

static void check_pages(void *arg)
{
	struct mapping *m = arg;
	unsigned int i;

	for (i = 0; i < m->pages; ++i)
		if (READ_ONCE(m->data[i * (PAGE_SIZE / sizeof(u32))]) !=
		    (m->seed ^ i))
			return;
	atomic_inc(&m->checked);
}

static int __init test_unmap(void)
{
	static const unsigned int sizes[] = { 64, 1024, 1024, 1024 };
	unsigned int run;

	if (!of_device_is_compatible(of_root, "linux,dummy-virt") ||
	    !of_device_is_compatible(of_root, "polaroid,midb147pce51") ||
	    num_online_cpus() != 4 || PAGE_SIZE != 4096)
		return -ENODEV;

	vm_unmap_aliases();
	for (run = 0; run < ARRAY_SIZE(sizes); ++run) {
		struct mapping m = {
			.pages = sizes[run],
			.seed = 0x31260000U + (run << 12),
			.checked = ATOMIC_INIT(0),
		};
		unsigned int i;
		ktime_t start;
		s64 elapsed;

		m.data = vmalloc(m.pages * PAGE_SIZE);
		if (!m.data)
			return -ENOMEM;
		for (i = 0; i < m.pages; ++i)
			WRITE_ONCE(m.data[i * (PAGE_SIZE / sizeof(u32))], m.seed ^ i);
		on_each_cpu(check_pages, &m, 1);
		start = ktime_get();
		vfree(m.data);
		vm_unmap_aliases();
		elapsed = ktime_us_delta(ktime_get(), start);
		if (atomic_read(&m.checked) != 4 || elapsed <= 0)
			return -EIO;
		pr_info("MID4X10-unmap run=%u pages=%u checked=4 us=%lld\n",
			run, m.pages, elapsed);
	}
	return 0;
}
module_init(test_unmap);
MODULE_DESCRIPTION("Diskless four-core Polaroid QEMU VMAP test");
MODULE_LICENSE("GPL");
