"""Compile the lab driver's actual guard with host substitutes for hardware reads."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


PREAMBLE = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>

#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define BIT(n) (1U << (n))
#define __IOMMU_DOMAIN_PAGING BIT(0)
#define dev_err_probe(dev, error, ...) (error)
#define IS_ERR(ptr) (!(ptr))
#define PTR_ERR(ptr) (-ENOENT)

struct device_node { int present; };
struct regmap { unsigned mode; };
struct iommu_domain { unsigned type; };
struct device { struct device_node *of_node; };
struct hantro_variant { int num_clocks; };
struct hantro_dev {
    struct device *dev;
    struct hantro_variant *variant;
    struct { unsigned long clk; } clocks[5];
};

static struct iommu_domain domain = { __IOMMU_DOMAIN_PAGING };
static struct regmap grf;
static bool board = true, attached = true, syscon = true;
static int reads, writes, puts_count, read_status, set_status;

static bool of_machine_is_compatible(const char *name) {
    return board && !strcmp(name, "polaroid,midb147pce51");
}
static struct iommu_domain *iommu_get_domain_for_dev(struct device *dev) {
    return dev && attached ? &domain : NULL;
}
static struct regmap *syscon_regmap_lookup_by_phandle(struct device_node *node, const char *name) {
    return node && syscon && !strcmp(name, "rockchip,grf") ? &grf : NULL;
}
static int regmap_read(struct regmap *map, int reg, unsigned *out) {
    assert(reg == 0x144);
    ++reads;
    *out = map->mode;
    return read_status;
}
static struct device_node *of_get_child_by_name(struct device_node *node, const char *name) {
    assert(!strcmp(name, "clock-plan"));
    return node->present ? node : NULL;
}
static int of_clk_set_defaults(struct device_node *node, bool supplier) {
    assert(node && !supplier && reads && !(grf.mode & BIT(15)));
    ++writes;
    return set_status;
}
static void of_node_put(struct device_node *node) { assert(node); ++puts_count; }
static unsigned long clk_get_rate(unsigned long clk) { return clk; }
"""

CASES = r"""
int main(void) {
    struct device_node node = {1};
    struct device dev = {&node};
    struct hantro_variant variant = {5};
    struct hantro_dev vpu = {&dev, &variant, {{297000000}, {74250000}, {297000000},
                                             {74250000}, {198000000}}};
    board = false;
    assert(mid4x10_vdpu_preflight(&vpu) == -ENODEV);
    board = true;
    attached = false;
    assert(mid4x10_vdpu_preflight(&vpu) == -ENODEV);
    attached = true;
    domain.type = BIT(1); // Identity domain.
    assert(mid4x10_vdpu_preflight(&vpu) == -ENODEV);
    domain.type = __IOMMU_DOMAIN_PAGING;
    syscon = false;
    assert(mid4x10_vdpu_preflight(&vpu) == -ENOENT);
    assert(!reads);
    syscon = true;
    read_status = -EIO;
    assert(mid4x10_vdpu_preflight(&vpu) == -EIO);
    read_status = 0;
    grf.mode = BIT(15);
    assert(mid4x10_vdpu_preflight(&vpu) == -EBUSY);
    grf.mode = BIT(10);
    node.present = 0;
    assert(mid4x10_vdpu_preflight(&vpu) == -EINVAL);
    assert(!writes && !puts_count);
    node.present = 1;
    set_status = -EIO;
    assert(mid4x10_vdpu_preflight(&vpu) == -EIO);
    assert(writes == 1 && puts_count == 1);
    set_status = 0;
    assert(!mid4x10_vdpu_preflight(&vpu));
    assert(!mid4x10_vdpu_resume(&vpu));
    for (int i = 0; i < 5; ++i) {
        ++vpu.clocks[i].clk;
        assert(mid4x10_vdpu_resume(&vpu) == -EINVAL);
        --vpu.clocks[i].clk;
    }
    grf.mode = BIT(15);
    assert(mid4x10_vdpu_resume(&vpu) == -EBUSY);
    assert(writes == 2 && puts_count == 2);
}
"""


@unittest.skipUnless(shutil.which("cc"), "requires host compiler")
class VdpuGuardTest(unittest.TestCase):
    def test_resource_checks(self):
        patch = Path(__file__).with_name("kernel") / "mid4x10-vdpu.patch"
        added = "\n".join(line[1:] for line in patch.read_text().splitlines() if line.startswith("+"))
        start = added.index("static int mid4x10_vdpu_check(")
        end = added.index("static const char * const mid4x10_vdpu_clocks", start)
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "guard"
            subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", binary],
                           input=PREAMBLE + added[start:end] + CASES, text=True, check=True)
            subprocess.run([binary], check=True, cwd=tmp)
