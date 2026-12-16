# XY pad range: which window the engine clamps to (2026-11-05)

Question (TODO, 2026-09-12): the XY pad's range seemed to disagree between the
workspace and `/vc.json` for widget 0. Which one does the engine clamp to?

## Answer

There is no disagreement. The workspace stores the window as
`<Window hMin="0" hMax="0" vMin="0" vMax="256"/>` (DeluxeEventos.qxw line
7009; `<Pan>`/`<Tilt>` carry only `Position`, not `Min`/`Max`), and `/vc.json`
reports exactly that element as `horizontalRange {min:0,max:0}` and
`verticalRange {min:0,max:256}`. The engine clamps output to that window:

- DeluxeEventos widget 0 ("Movimiento Cabezas"): pan is pinned. Sending
  `0|XYPAD|255.99|0` moves only Pan fine (DMX 2 on the CromoWash100 at
  address 1) to 255; Pan coarse (DMX 1) stays 0 at every position, so the
  whole pad covers 1/256 of pan travel. `x=127` gives the same output as
  `x=255.99`. Tilt uses the full range (`vMax` 256 is clamped to 255): DMX 3
  goes 0, 127, 255 for y 0, 127, 255.99. `deluxeeventos-widget0.txt`.
- Vibra.qxw widget 293 ("Cabezas", the current show): no `<Window>` element,
  so the default 0..255 applies; `/vc.json` says `{0,255}` on both axes and
  both axes reach 255 coarse. `vibra-widget293.txt`.

Matches QLC+ 5.2.2 source: `VCXYPad::writeDMX` clamps the 16-bit position to
`[hMin<<8, hMax<<8|0xFF]` and `[vMin<<8, vMax<<8|0xFF]` (tag `QLC+_5.2.2`,
`qmlui/virtualconsole/vcxypad.cpp`).

So `/vc.json`'s ranges are the authoritative window, and a desk mapping a
finger onto a pad must map onto them. `show/vibra.desk.json` in
spectalive/dmxdesk binds no XY pad today.

## Method

A local QLC+ 5.2.2 (`qlcplus-qml`, banner in each output) served a temporary
copy of each workspace on the MacBook, with no DMX interface on USB and no other
QLC+ running. A probe sent the pad positions over the web socket and read the
universe back through `QLC+API|getChannelsValues|1|1|512`, so the values are what
the engine writes, not a measurement on the DMX wire. Both outputs list all 512
channels, unchanged ones included; `*` marks a channel that moved.

## What the probe did not guarantee

The probe is not kept here, because it is not safe to run again as it was:

- It stripped the workspace's I/O patches with an expression that depends on the
  order of the XML attributes, and checked the result with the same expression.
  Both outputs print `I/O patches left in copy: 0`, which that check cannot prove.
- It accepted an empty or short reply from QLC+ as a reading. Neither recorded
  run was affected: both hold 512 consecutive channels with a value each.

A new probe has to edit and check the workspace as XML, require exactly 512
unique channels in every reply, and have tests for reordered attributes, a patch
that survives and a malformed reply. Never point one at a workspace on a machine
that drives lights.
