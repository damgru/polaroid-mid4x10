# Experimental patches, not applied

Nothing here is part of the build, and nothing here has run on the tablet.

## `rk816-regulators.patch`

Describes the RK816 regulators in the board DTS, gives lima `vdd_logic` as
`mali-supply`, and restores the GPU operating points up to 480 MHz. Made
against 593686e and built once as a DTB on 2026-11-02; the schema check
output is inside the patch.

Do not apply it whole. v103 combined the RK816 rails, CPU scaling and GPU
devfreq and left the tablet unresponsive (`docs/journal.md`). Since then
`main` runs PSCI v0.1 with the GPU fixed at 297 MHz. Before testing:

1. Have a recovery path ready: the tablet may not boot.
2. Rebase onto the current DTS and regenerate patch 0017 from it.
3. Enable the rails alone, with the GPU clock still fixed, and check voltage and
   repeated reboots.
4. Only then add devfreq, and hold a sustained GPU load.
