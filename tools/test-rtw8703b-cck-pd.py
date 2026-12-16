#!/usr/bin/env python3
"""Compare patch 0021's CCK packet-detection policy with the vendor function.

The two rtw8703b functions and the lines after rtw_phy_init() are compiled from
the patch itself. rtw_phy_cck_pd() and the vendor's
odm_cck_packet_detection_thresh() and odm_write_cck_cca_thres() are transcribed
below, because neither source is in this repository. This checks the policy
arithmetic only. tools/test-rtw8703b-cck-pd-kernel.sh runs the real driver path
under KUnit. Neither shows radio behaviour.
"""
from pathlib import Path
import random
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1] / "kernel/mainline/experimental"
CORE = ROOT / "0020-wifi-rtw88-let-a-chip-choose-its-CCK-packet-detectio.patch"
CHIP = ROOT / "0021-wifi-rtw88-8703b-set-the-CCK-packet-detection-thresh.patch"

HARNESS = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
typedef uint8_t u8;
typedef uint32_t u32;
enum { CCK_PD_LV0, CCK_PD_LV1, CCK_PD_LV2, CCK_PD_LV3, CCK_PD_LV4, CCK_PD_LV_MAX };
enum { RTW_CHANNEL_WIDTH_20 = 0, RF_PATH_A = 0 };
#define CCK_FA_AVG_RESET 0xffffffff
#define REG_CCK_PD_TH 0x0a0a
struct rtw_dm_info { u8 cck_pd_lv[2][4]; u32 cck_fa_avg; u32 cck_fa_cnt; u8 min_rssi; };
struct rtw_dev { struct rtw_dm_info dm_info; bool assoc; u8 reg; unsigned int writes; };
static bool rtw_is_assoc(struct rtw_dev *d) { return d->assoc; }
static void rtw_write8(struct rtw_dev *d, u32 addr, u8 val)
{
    if (addr == REG_CCK_PD_TH) { d->reg = val; d->writes++; }
}
@FUNCTIONS@
/* rtw_phy_init() with the driver's rtw_phy_cck_pd_init(), then the patch's lines. */
static void power_on(struct rtw_dev *rtwdev)
{
    for (int i = 0; i < 2; i++)
        for (int j = 0; j < 4; j++)
            rtwdev->dm_info.cck_pd_lv[i][j] = CCK_PD_LV0;
    rtwdev->dm_info.cck_fa_avg = CCK_FA_AVG_RESET;
    rtwdev->reg = 0x83; /* rtw8703b_tables.c: 0xA08 = 0x8C838300 */
@INIT@
}
/* rtw_phy_cck_pd() from phy.c at 28924df2a, with patch 0020's hook. */
static void driver_step(struct rtw_dev *rtwdev, u32 cck_fa)
{
    struct rtw_dm_info *dm_info = &rtwdev->dm_info;
    u8 level;

    if (dm_info->cck_fa_avg == CCK_FA_AVG_RESET)
        dm_info->cck_fa_avg = cck_fa;
    else
        dm_info->cck_fa_avg = (dm_info->cck_fa_avg * 3 + cck_fa) >> 2;
    level = rtw8703b_cck_pd_lv(rtwdev);
    if (level >= CCK_PD_LV_MAX)
        return;
    rtw8703b_phy_cck_pd_set(rtwdev, level);
}
/* The vendor's state: odm_dig_init() sets the threshold, and the adapter
 * allocation is zeroed, so the average starts at 0. */
static u8 vendor_cur = 0x83;
static u32 vendor_ma = 0;
static unsigned int vendor_writes = 0;
static void vendor_step(bool is_linked, u8 rssi_min, u32 cnt_cck_fail)
{
    u8 cur = vendor_cur;

    if (vendor_ma == 0xffffffff)
        vendor_ma = cnt_cck_fail;
    else
        vendor_ma = ((vendor_ma << 1) + vendor_ma + cnt_cck_fail) >> 2;
    if (is_linked) {
        if (rssi_min > 35)
            cur = 0xcd;
        else if (rssi_min > 20) {
            if (vendor_ma > ((0x300 >> 1) + (0x300 >> 3)))
                cur = 0xcd;
            else if (vendor_ma < (0x200 >> 1))
                cur = 0x83;
        } else if (rssi_min > 7)
            cur = 0x83;
        else
            cur = 0x40;
    } else {
        if (vendor_ma > 0x400)
            cur = 0x83;
        else if (vendor_ma < 0x200)
            cur = 0x40;
    }
    if (vendor_cur != cur) {
        vendor_writes++;
        vendor_ma = 0xffffffff;
    }
    vendor_cur = cur;
}
int main(void)
{
    static struct rtw_dev dev;
    int assoc, rssi;
    unsigned int fa;

    power_on(&dev);
    while (scanf("%d %d %u", &assoc, &rssi, &fa) == 3) {
        dev.assoc = assoc;
        dev.dm_info.min_rssi = rssi;
        driver_step(&dev, fa);
        vendor_step(assoc, rssi, fa);
        printf("%x %u %u %x %u %u\n", dev.reg, dev.writes, dev.dm_info.cck_fa_avg,
               vendor_cur, vendor_writes, vendor_ma);
    }
    return 0;
}
'''


def added_source(patch):
    return [line[1:] for line in patch.read_text().splitlines() if line.startswith("+")]


def harness(mutate):
    lines = added_source(CHIP)
    source = "\n".join(lines)
    functions = "\n".join(
        re.search(r"static (?:u8|void) " + name + r"\(.*?\n\}", source, re.S).group()
        for name in ("rtw8703b_cck_pd_lv", "rtw8703b_phy_cck_pd_set")
    )
    # The added statements that follow the context line rtw_phy_init(rtwdev).
    text = CHIP.read_text()
    block = text.split(" \trtw_phy_init(rtwdev);\n", 1)[1]
    init = "\n".join(
        line[1:] for line in block.split("\n \n", 1)[0].splitlines() if line.startswith("+")
    )
    assert "cck_fa_avg = 0" in init and "CCK_PD_LV1" in init, init
    code = HARNESS.replace("@FUNCTIONS@", functions).replace("@INIT@", init)
    return mutate(code)


def run(steps, mutate=lambda code: code):
    with tempfile.TemporaryDirectory(prefix="taq102-cck-pd-") as directory:
        source = Path(directory) / "harness.c"
        binary = Path(directory) / "harness"
        source.write_text(harness(mutate))
        subprocess.run(
            ["cc", "-std=c11", "-Wall", "-Werror", "-O1", "-o", str(binary), str(source)],
            check=True,
        )
        stdin = "".join(f"{int(a)} {r} {f}\n" for a, r, f in steps)
        out = subprocess.run([str(binary)], input=stdin, capture_output=True, text=True, check=True)
    rows = []
    for line in out.stdout.splitlines():
        reg, writes, avg, vendor_reg, vendor_writes, vendor_avg = line.split()
        rows.append(((int(reg, 16), int(writes), int(avg)),
                     (int(vendor_reg, 16), int(vendor_writes), int(vendor_avg))))
    return rows


def boundary_steps():
    steps = []
    for assoc in (False, True):
        for rssi in (0, 7, 8, 20, 21, 35, 36, 100):
            for first in (0, 100, 255, 256, 479, 480, 481, 511, 512, 1023, 1024, 1025, 65535):
                for second in (0, 256, 480, 481, 512, 1024, 1025, 65535):
                    steps += [(assoc, rssi, first), (assoc, rssi, second), (assoc, rssi, first)]
    return steps


def random_steps(count):
    rng = random.Random(102)
    steps = []
    assoc, rssi = False, 30
    for _ in range(count):
        if rng.random() < 0.05:
            assoc = rng.random() < 0.7
        if rng.random() < 0.3:
            rssi = rng.randint(0, 100)
        scale = rng.choice((64, 600, 1400, 65535))
        steps.append((assoc, rssi, rng.randint(0, scale)))
    return steps


def diverges(mutate, steps):
    return any(driver != vendor for driver, vendor in run(steps, mutate))


def main():
    core = CORE.read_text()
    assert "+\tu8 (*cck_pd_lv)(struct rtw_dev *rtwdev);" in core
    assert "+\t\treturn rtwdev->chip->ops->cck_pd_lv(rtwdev);" in core
    chip = CHIP.read_text()
    assert "+\t.cck_pd_lv\t\t= rtw8703b_cck_pd_lv," in chip
    assert "+\t.cck_pd_set\t\t= rtw8703b_phy_cck_pd_set," in chip

    # A step where the first sample would differ if the average started reset.
    rows = run([(True, 30, 400), (True, 30, 800)])
    assert rows[0][0] == rows[0][1] == (0x83, 0, 100), rows[0]
    assert rows[1][0] == rows[1][1] == (0x83, 0, 275), rows[1]

    # The write happens once and restarts the average on the next sample.
    rows = run([(False, 0, 0), (False, 0, 700), (False, 0, 0)])
    assert rows[0][0] == rows[0][1] == (0x40, 1, 0xffffffff), rows[0]
    assert rows[1][0] == rows[1][1] == (0x40, 1, 700), rows[1]

    steps = boundary_steps() + random_steps(400000)
    rows = run(steps)
    for index, (driver, vendor) in enumerate(rows):
        assert driver == vendor, (index, steps[index], driver, vendor)
    assert len(rows) == len(steps)
    assert {row[0][0] for row in rows} == {0x40, 0x83, 0xcd}

    # A nonzero first sample is what exposes a wrong initial average.
    probe = [(True, 30, 400)] + boundary_steps() + random_steps(20000)
    for old, new in (("cck_fa_avg > 480", "cck_fa_avg > 500"),
                     ("cck_fa_avg < 256", "cck_fa_avg < 200"),
                     ("cck_fa_avg > 1024", "cck_fa_avg > 900"),
                     ("cck_fa_avg < 512", "cck_fa_avg < 450"),
                     ("rssi > 35", "rssi > 40"),
                     ("rssi > 7", "rssi > 9"),
                     ("rtwdev->dm_info.cck_fa_avg = 0;", "(void)0;"),
                     ("dm_info->cck_fa_avg = CCK_FA_AVG_RESET;\n\tdm_info->cck_pd_lv", "dm_info->cck_pd_lv"),
                     ("{ 0x40, 0x83, 0xcd }", "{ 0x40, 0x83, 0xdd }")):
        def mutate(code):
            assert old in code, old
            return code.replace(old, new)
        assert diverges(mutate, probe), f"mutation not caught: {old}"

    print(f"ok: {len(rows)} steps match the vendor policy; 9 mutations caught")


if __name__ == "__main__":
    main()
